"""Hang seat (挂牌端): put an approved opening on the foyer wall and register
it, independently of how the mounting basis was recovered.

The hang seat handles only its own local facts:

* which **boards** the wall rack offers and the **face width** each can hold --
  one wide board (integral backboard / 一体背板) or two narrow boards
  (independent positioning / 独立定位);
* the **adjustable fixed points** (anchors) on each board -- a mount needs a
  certain number of *available* anchors, and if one that is allowed on site is
  gone the mount fails even when the halves still pair;
* that day's **guide permit** -- the operation category and the seam offset it
  tolerates (the two trials must use the same category);
* the foyer's **existing occupancy** -- boards already booked, e.g. b's lecture
  that must take the sole wide board for its window.

It consumes a mounting-basis bundle from the fabrication seat, fabricates the
plaque image(s), *registers* a real installation (board, position, installed /
takedown time), and can report where a plaque actually is and when it comes
down.

The cross-seam ruler is the subtle part.  A ruler reading is usable only when
(a) both halves are mounted, (b) the measured seam offset is inside the
permit's tolerance, and (c) the comparison-mark segments needed to interpolate
the reading are all visible.  ``both halves on the wall`` is **not** the same
as ``ruler usable``: if a comparison-mark segment is hidden (for instance after
one narrow rack is swapped in the afternoon), the reading cannot be certified
even though both halves are still on the wall.
"""

import os

from .image import Img, load_png_file, save_png_file

WHITE = (250, 250, 247)
INK = (30, 30, 30)
RULE = (60, 60, 60)
SEAM = (200, 30, 30)
BORDER = (150, 150, 150)

_MARGIN = 14
_HEADER = 26
_FOOTER = 20


class MountRejected(Exception):
    """The hang seat cannot mount this bundle as asked (carries a reason)."""

    def __init__(self, reason, reasons=None):
        super().__init__(reason)
        self.reasons = list(reasons or [reason])


# ------------------------------------------------------------------ helpers

def _overlaps(iv, at):
    return iv["from"] <= at < iv["to"]


def _mark_segments_for_role(role, n_segments):
    """Which comparison-mark segments a placement physically carries.

    Integral (one continuous backboard): every segment lives on that board.
    Split: the left half carries the seam's leading segments and the right half
    the trailing ones -- a mark near the seam is the one that can be lost when
    a rack is swapped.
    """
    mid = n_segments // 2
    if role == "joined":
        return list(range(n_segments))
    if role == "left":
        return list(range(0, mid))
    if role == "right":
        return list(range(mid, n_segments))
    raise ValueError("bad placement role %r" % role)


def load_halves(evidence):
    left = load_png_file(evidence["halves"]["left"])
    right = load_png_file(evidence["halves"]["right"])
    return left, right


# ---------------------------------------------------------------- hang seat

class WallSeat:
    """A self-contained hang seat for one foyer wall."""

    def __init__(self, config, out_dir, *, n_marks=8):
        self.config = config
        self.out_dir = out_dir
        self.n_marks = n_marks
        os.makedirs(out_dir, exist_ok=True)
        self._installs = {}
        self._counter = 0

    # -- local facts ----------------------------------------------------

    def _board(self, board_id):
        for b in self.config["boards"]:
            if b["id"] == board_id:
                return b
        raise KeyError(board_id)

    def _board_free(self, board_id, at):
        """A board is unavailable if an external occupancy books it, or if one
        of this seat's own plaques is still mounted on it at ``at``."""
        for occ in self.config.get("occupancy", []):
            if occ["board"] == board_id and _overlaps(occ, at):
                return False, occ
        for rec in self._installs.values():
            if rec["status"] != "installed":
                continue
            if not any(p["board"] == board_id for p in rec["placements"]):
                continue
            if rec.get("takedown_at") is None or at < rec["takedown_at"]:
                return False, {"id": "own:%s" % rec["id"],
                               "from": rec.get("installed_at"),
                               "to": rec.get("takedown_at")}
        return True, None

    def set_anchor_available(self, board_id, anchor_id, available):
        """On-site fact: an adjustable fixed point is / is not usable today."""
        for b in self.config["boards"]:
            if b["id"] == board_id:
                for a in b.get("anchors", []):
                    if a["id"] == anchor_id:
                        a["available"] = available
                        return
        raise KeyError((board_id, anchor_id))

    def set_measured_seam_offset(self, install_id, offset_px):
        """A fresh on-site measurement of the cross-seam offset (e.g. a rehang
        that shifted the halves a little).  Overrides the mount-time offset the
        permit tolerance is checked against."""
        self._installs[install_id]["seam_offset_px"] = int(offset_px)

    def _pick_anchors(self, board_id, need, face_w):
        b = self._board(board_id)
        anchors = [a for a in b.get("anchors", []) if a.get("available", True)]
        if len(anchors) < need:
            return None, ("board %s offers %d usable fixed points but the "
                          "mount needs %d (an allowed fixed point is missing "
                          "on site)" % (board_id, len(anchors), need))
        chosen = []
        for a in anchors:
            lo, hi = a.get("adjust", [0, 10 ** 9])
            if lo <= 0 and hi >= face_w:
                chosen.append(a)
            if len(chosen) == need:
                return chosen, None
        return None, ("board %s: no %d adjustable fixed points can reach the "
                      "required face position" % (board_id, need))

    def permit(self, permit_id):
        return self.config["permits"].get(permit_id)

    # -- trial (试挂): decide without touching the wall ------------------------

    def trial_mount(self, evidence, *, permit_id, at, anchors_required=None,
                    design="auto"):
        """Pre-flight a mount without touching the wall.  An unusable mounting
        basis fails here just as it would on the real mount."""
        if not evidence.get("usable"):
            raise MountRejected(
                "mounting basis is not usable: "
                + "; ".join(evidence.get("reasons") or ["unknown"]),
                evidence.get("reasons"))
        if evidence.get("kind") == "single":
            raise MountRejected("trial of an opening requires opening evidence")
        return self._plan(evidence, permit_id=permit_id, at=at,
                          anchors_required=anchors_required, commit=False,
                          design=design)

    # -- real mount -----------------------------------------------------------

    def mount(self, evidence, *, permit_id, at, takedown_at=None,
              anchors_required=None, design="auto"):
        if not evidence.get("usable"):
            raise MountRejected(
                "mounting basis is not usable: "
                + "; ".join(evidence.get("reasons") or ["unknown"]),
                evidence.get("reasons"))
        if evidence.get("kind") == "single":
            return self._mount_single(evidence, permit_id=permit_id, at=at,
                                      takedown_at=takedown_at)
        plan = self._plan(evidence, permit_id=permit_id, at=at,
                          anchors_required=anchors_required, commit=True,
                          design=design)
        plan["install"].update(installed_at=at, takedown_at=takedown_at,
                               status="installed", hidden_mark_segments=[])
        self._installs[plan["install"]["id"]] = plan["install"]
        return plan

    # -- the planner ---------------------------------------------------------

    def _plan(self, evidence, *, permit_id, at, anchors_required, commit,
              design="auto"):
        permit = self.permit(permit_id)
        if permit is None:
            raise MountRejected("no guide permit %r" % permit_id)
        if not (permit["from"] <= at < permit["to"]):
            raise MountRejected("guide permit %r is not valid at %s"
                                % (permit_id, at))
        if evidence.get("kind") != "opening":
            raise MountRejected("the wide/narrow board model mounts an "
                                "opening, not a %r" % evidence.get("kind"))
        if evidence["seam"]["orientation_detected"]["rot_cw"] != 0:
            raise MountRejected("right half is turned relative to the left; "
                                "cannot present as one opening")

        page = evidence["page_dims"]
        half_w, half_h = page["w"], page["h"]
        joined_w = half_w * 2
        n_req = anchors_required or {"integral": 2, "split": 1}
        wide_boards = [b for b in self.config["boards"] if b["kind"] == "wide"]
        narrow_boards = [b for b in self.config["boards"] if b["kind"] == "narrow"]

        reasons = []
        allow_integral = design in ("auto", "integral")
        allow_split = design in ("auto", "split")
        for b in (wide_boards if allow_integral else []):
            free, occ = self._board_free(b["id"], at)
            if not free:
                reasons.append("wide board %s is occupied at %s by %s"
                               % (b["id"], at, occ.get("id")))
                continue
            if b["face_w"] < joined_w:
                reasons.append("wide board %s face width %d cannot hold the "
                               "joined opening %d"
                               % (b["id"], b["face_w"], joined_w))
                continue
            anchors, why = self._pick_anchors(b["id"], n_req["integral"],
                                              joined_w)
            if anchors is None:
                reasons.append(why)
                continue
            return self._make_plan(
                evidence, permit, at, kind="integral",
                placements=[{"board": b["id"], "role": "joined",
                             "anchors": [a["id"] for a in anchors]}],
                commit=commit)

        if not allow_split or len(narrow_boards) < 2:
            raise MountRejected(
                "no wide board usable and split mounting not available; "
                "cannot mount", reasons)
        candidates = []
        for b in (narrow_boards if allow_split else []):
            free, occ = self._board_free(b["id"], at)
            if not free:
                reasons.append("narrow board %s is occupied at %s by %s"
                               % (b["id"], at, occ.get("id")))
                continue
            if b["face_w"] < half_w:
                reasons.append("narrow board %s face width %d cannot hold a "
                               "half of width %d"
                               % (b["id"], b["face_w"], half_w))
                continue
            anchors, why = self._pick_anchors(b["id"], n_req["split"], half_w)
            if anchors is None:
                reasons.append(why)
                continue
            candidates.append((b, anchors))
        if len(candidates) < 2:
            raise MountRejected(
                "cannot split the opening across two narrow boards: "
                + "; ".join(reasons or ["not enough free narrow boards"]),
                reasons)
        left_b, left_a = candidates[0]
        right_b, right_a = candidates[1]
        return self._make_plan(
            evidence, permit, at, kind="split",
            placements=[
                {"board": left_b["id"], "role": "left",
                 "anchors": [a["id"] for a in left_a]},
                {"board": right_b["id"], "role": "right",
                 "anchors": [a["id"] for a in right_a]}],
            commit=commit)

    def _make_plan(self, evidence, permit, at, *, kind, placements, commit):
        self._counter += 1
        install_id = "PLQ-%s-%04d" % (at[:10], self._counter)
        epoch = 1 + sum(1 for i in self._installs.values()
                        if i.get("evidence_fingerprint")
                        == evidence["fingerprint"])

        marks = []
        rendered = []
        if kind == "integral":
            for s in _mark_segments_for_role("joined", self.n_marks):
                marks.append({"segment": s,
                              "board": placements[0]["board"]})
        else:
            for pl in placements:
                for s in _mark_segments_for_role(pl["role"], self.n_marks):
                    marks.append({"segment": s, "board": pl["board"]})

        if commit:
            left, right = load_halves(evidence)
            if kind == "integral":
                face_w = self._board(placements[0]["board"])["face_w"]
                png = self._render_integral(evidence, left, right,
                                            face_w=face_w, page_h=left.h,
                                            install_id=install_id)
                rendered.append({"role": "joined",
                                 "board": placements[0]["board"], "png": png})
            else:
                for pl in placements:
                    face_w = self._board(pl["board"])["face_w"]
                    png = self._render_half(left, right, role=pl["role"],
                                            face_w=face_w, page_h=left.h,
                                            install_id=install_id)
                    rendered.append({"role": pl["role"],
                                     "board": pl["board"], "png": png})

        install = {
            "id": install_id,
            "kind": kind,
            "permit": {"id": permit["id"], "category": permit["category"],
                       "seam_offset_tolerance_px":
                       permit["seam_offset_tolerance_px"]},
            "placements": [
                {"board": p["board"], "role": p["role"],
                 "anchors": list(p["anchors"])}
                for p in placements],
            "comparison_marks": marks,
            "rendered": rendered,
            "joined_w": evidence["page_dims"]["w"] * 2,
            "seam_offset_px": evidence["seam"]["seam_offset_px"],
            "evidence_fingerprint": evidence["fingerprint"],
            "evidence": {k: v for k, v in evidence.items() if k != "halves"},
            "positioning_epoch": epoch,
            "positions_valid": True,
            "installed_at": None,
            "takedown_at": None,
            "invalidated_at": None,
            "hidden_mark_segments": [],
            "status": "planned",
        }
        return {"install": install,
                "boards": [p["board"] for p in placements]}

    def _mount_single(self, evidence, *, permit_id, at, takedown_at):
        """Mount one approved page as a narrow figure (no seam, no ruler).

        This is how the wall starts: a narrow qualified figure satisfies the
        guide while the wide/split opening is being settled.  It occupies a
        narrow board and never claims a seam reading."""
        permit = self.permit(permit_id)
        if permit is None:
            raise MountRejected("no guide permit %r" % permit_id)
        if not (permit["from"] <= at < permit["to"]):
            raise MountRejected("guide permit %r is not valid at %s"
                                % (permit_id, at))
        page_w = evidence["page_dims"]["w"]
        page_h = evidence["page_dims"]["h"]
        reasons = []
        for b in self.config["boards"]:
            if b["kind"] != "narrow":
                continue
            free, occ = self._board_free(b["id"], at)
            if not free:
                reasons.append("narrow board %s occupied at %s by %s"
                               % (b["id"], at, occ.get("id")))
                continue
            if b["face_w"] < page_w:
                reasons.append("narrow board %s face width %d cannot hold "
                               "the figure %d" % (b["id"], b["face_w"], page_w))
                continue
            anchors, why = self._pick_anchors(b["id"], 1, page_w)
            if anchors is None:
                reasons.append(why)
                continue
            self._counter += 1
            install_id = "PLQ-%s-%04d" % (at[:10], self._counter)
            png = self._render_single(evidence, face_w=b["face_w"],
                                      page_h=page_h, install_id=install_id)
            rec = {
                "id": install_id,
                "kind": "single",
                "permit": {"id": permit["id"],
                           "category": permit["category"],
                           "seam_offset_tolerance_px":
                           permit["seam_offset_tolerance_px"]},
                "placements": [{"board": b["id"], "role": "single",
                                "anchors": [a["id"] for a in anchors]}],
                "comparison_marks": [],
                "rendered": [{"role": "single", "board": b["id"], "png": png}],
                "joined_w": page_w,
                "seam_offset_px": None,
                "evidence_fingerprint": evidence["fingerprint"],
                "evidence": {k: v for k, v in evidence.items()
                             if k != "halves"},
                "positioning_epoch": 1,
                "positions_valid": True,
                "installed_at": at,
                "takedown_at": takedown_at,
                "invalidated_at": None,
                "hidden_mark_segments": [],
                "status": "installed",
            }
            self._installs[install_id] = rec
            return {"install": rec, "boards": [b["id"]]}
        raise MountRejected("no narrow board can hold the figure: "
                            + "; ".join(reasons), reasons)

    # -- rendering -----------------------------------------------------------

    def _canvas(self, face_w, page_h):
        h = _HEADER + page_h + _FOOTER
        return Img.filled(face_w + 2 * _MARGIN, h, WHITE)

    def _draw_ruler(self, img, x0, y0, w, h, segment_ids):
        """A cross-seam ruler; only the placement's own comparison-mark
        segments are drawn labelled, the rest stay faint."""
        img.hline(x0, x0 + w, y0 + h - 1, RULE)
        for s in range(self.n_marks):
            x = x0 + (w - 1) * (s + 1) // (self.n_marks + 1)
            if s in segment_ids:
                img.vline(x, y0 + h - 9, y0 + h - 1, RULE)
                img.draw_text(x + 2, y0 + h - 18, str(s), RULE, scale=1)
            else:
                img.vline(x, y0 + h - 5, y0 + h - 1, BORDER)

    def _render_integral(self, evidence, left, right, *, face_w, page_h,
                         install_id):
        canvas = self._canvas(face_w, page_h)
        joined = left.hconcat(right)
        cx = _MARGIN + (face_w - joined.w) // 2
        canvas.paste(joined, cx, _HEADER)
        canvas.vline(cx + left.w, _HEADER, _HEADER + page_h, SEAM)
        self._draw_ruler(canvas, cx, _HEADER, joined.w, page_h,
                         set(range(self.n_marks)))
        canvas.draw_text(cx, 8, "OPENING %s" % install_id[-9:], INK, scale=2)
        path = os.path.join(self.out_dir, "%s-opening.png" % install_id)
        save_png_file(canvas, path)
        return path

    def _render_half(self, left, right, *, role, face_w, page_h, install_id):
        img = left if role == "left" else right
        canvas = self._canvas(face_w, page_h)
        cx = _MARGIN + (face_w - img.w) // 2
        canvas.paste(img, cx, _HEADER)
        edge = cx + img.w - 1 if role == "left" else cx
        canvas.vline(edge, _HEADER, _HEADER + page_h, SEAM)
        self._draw_ruler(canvas, cx, _HEADER, img.w, page_h,
                         set(_mark_segments_for_role(role, self.n_marks)))
        canvas.draw_text(cx, 8, "%s %s" % (install_id[-9:], role.upper()),
                         INK, scale=2)
        path = os.path.join(self.out_dir, "%s-%s.png" % (install_id, role))
        save_png_file(canvas, path)
        return path

    def _render_single(self, evidence, *, face_w, page_h, install_id):
        img = load_png_file(evidence["halves"]["single"])
        canvas = self._canvas(face_w, page_h)
        cx = _MARGIN + (face_w - img.w) // 2
        canvas.paste(img, cx, _HEADER)
        canvas.draw_text(cx, 8, "%s FIGURE" % install_id[-9:], INK, scale=2)
        path = os.path.join(self.out_dir, "%s-single.png" % install_id)
        save_png_file(canvas, path)
        return path

    # -- query / lifecycle ---------------------------------------------------

    def installs(self):
        return dict(self._installs)

    def query(self, install_id=None):
        if install_id is not None:
            return self._installs[install_id]
        return {i: {"kind": rec["kind"],
                    "boards": [p["board"] for p in rec["placements"]],
                    "installed_at": rec["installed_at"],
                    "takedown_at": rec["takedown_at"],
                    "status": rec["status"]}
                for i, rec in self._installs.items()}

    def _invalidate(self, rec, at, why):
        if rec["positions_valid"]:
            rec["positions_valid"] = False
            rec["invalidated_at"] = at
            rec["invalidation_reason"] = why

    def dismount(self, install_id, at):
        """Take the plaque down (a gap / 断档).  Old positioning dies here."""
        rec = self._installs[install_id]
        rec["status"] = "dismounted"
        rec["takedown_at"] = at
        self._invalidate(rec, at, "dismounted")
        return rec

    def swap_board(self, install_id, old_board, new_board, at, *,
                   hides_segments=()):
        """Replace one rack in the afternoon.

        The physical half is rehung on the replacement rack, so both halves can
        stay on the wall -- but the old positioning on the old rack is
        invalidated and a fresh install record (new epoch) is registered on the
        new rack.  The replacement rack may not carry every comparison-mark
        segment the old one did; those become hidden, which is exactly what
        makes the ruler unreadable while both halves remain mounted.
        """
        old = self._installs[install_id]
        self._invalidate(old, at, "rack %s swapped for %s" % (old_board, new_board))
        old["status"] = "swapped"

        new = {
            "id": "PLQ-%s-%04d" % (at[:10], self._counter + 1),
            "kind": old["kind"],
            "permit": dict(old["permit"]),
            "placements": [
                {"board": (new_board if p["board"] == old_board else p["board"]),
                 "role": p["role"], "anchors": list(p["anchors"])}
                for p in old["placements"]],
            "comparison_marks": [
                {"segment": m["segment"],
                 "board": (new_board if m["board"] == old_board else m["board"])}
                for m in old["comparison_marks"]],
            "rendered": old["rendered"],
            "joined_w": old["joined_w"],
            "seam_offset_px": old["seam_offset_px"],
            "evidence_fingerprint": old["evidence_fingerprint"],
            "evidence": old["evidence"],
            "positioning_epoch": old["positioning_epoch"] + 1,
            "positions_valid": True,
            "installed_at": at,
            "takedown_at": old.get("takedown_at"),
            "invalidated_at": None,
            "hidden_mark_segments": sorted(set(hides_segments)),
            "remount_of": install_id,
            "previous_epoch": old["positioning_epoch"],
            "status": "installed",
        }
        self._counter += 1
        self._installs[new["id"]] = new
        return new

    def remount(self, evidence, *, permit_id, at, takedown_at=None,
                previous_install=None, anchors_required=None):
        """Mount again after a gap, carrying the previous decision forward."""
        plan = self.mount(evidence, permit_id=permit_id, at=at,
                          takedown_at=takedown_at,
                          anchors_required=anchors_required)
        if previous_install and previous_install in self._installs:
            prev = self._installs[previous_install]
            plan["install"]["remount_of"] = previous_install
            plan["install"]["previous_epoch"] = prev["positioning_epoch"]
            plan["install"]["prior_decision"] = prev.get("decision")
            self._invalidate(prev, at, "superseded by remount %s"
                             % plan["install"]["id"])
        return plan

    def decide(self, install_id, *, at=None):
        """The decision the seat carries: which field measurements still let
        it promise a ruler reading, and when the old positioning must die."""
        rec = self._installs[install_id]
        reading = self.ruler_reading(install_id, at=at)
        decision = {
            "install_id": install_id,
            "positioning_epoch": rec["positioning_epoch"],
            "evidence_fingerprint": rec["evidence_fingerprint"],
            "ruler_usable": reading["usable"],
            "promised_value_px": reading["value_px"],
            "basis": {
                "both_halves_on_wall": reading["both_halves_on_wall"],
                "within_permit_tolerance":
                reading["within_permit_tolerance"],
                "marks_visible": reading["marks_visible"],
                "seam_offset_px": reading["seam_offset_px"],
            },
            "reasons": reading["reasons"],
            "old_positioning_valid": rec["positions_valid"],
            "invalidated_at": rec["invalidated_at"],
        }
        rec["decision"] = decision
        return decision

    # -- the ruler ---------------------------------------------------------

    def ruler_reading(self, install_id, *, at=None):
        """Read the cross-seam ruler off a registered install.

        ``usable`` requires all of: install on the wall, both halves mounted,
        measured seam offset inside the permit tolerance, and every needed
        comparison-mark segment visible.  Being present on the wall is not
        enough.
        """
        rec = self._installs[install_id]
        at = at or rec.get("installed_at") or "0000-00-00T00:00:00"
        on_wall = rec["status"] == "installed" and (
            rec.get("takedown_at") is None or at < rec["takedown_at"])
        both = (rec["kind"] == "integral"
                or {p["role"] for p in rec["placements"]}
                >= {"left", "right"})

        hidden = set(rec.get("hidden_mark_segments", []))
        needed = {m["segment"] for m in rec["comparison_marks"]}
        visible = {s for s in needed if s not in hidden}

        tol = rec["permit"]["seam_offset_tolerance_px"]
        within = rec["seam_offset_px"] <= tol

        reasons = []
        if not on_wall:
            reasons.append("install %s is not on the wall at %s (status %s)"
                           % (install_id, at, rec["status"]))
        if not both:
            reasons.append("both halves are not mounted")
        if not within:
            reasons.append("measured seam offset %d px exceeds the permit "
                           "tolerance %d px"
                           % (rec["seam_offset_px"], tol))
        missing = sorted(needed - visible)
        if missing:
            reasons.append("comparison-mark segment(s) %s are not visible"
                           % missing)

        usable = on_wall and both and within and not missing
        value = rec["seam_offset_px"] if usable else None
        return {
            "install_id": install_id,
            "at": at,
            "both_halves_on_wall": bool(on_wall and both),
            "seam_offset_px": rec["seam_offset_px"],
            "permit_tolerance_px": tol,
            "within_permit_tolerance": within,
            "needed_mark_segments": sorted(needed),
            "visible_mark_segments": sorted(visible),
            "marks_visible": not missing,
            "usable": usable,
            "value_px": value,
            "reasons": reasons,
        }
