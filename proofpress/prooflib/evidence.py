"""Fabrication seat (制件席): derive the *mounting basis* from an opening that
was actually read off the finished book in the field.

The shift-change proofreader (``foldcheck``) physically folds the delivered
sheets and reports what stands upright at each position.  What it exposes is
two halves of one opening: the image the reader sees on the left page and the
image on the right page, plus the provenance of each half -- which printed
sheet (fold run) it was cut from, in which signature, at which position, in
which edition.

From that *actual* reading -- never from the expected page order in the signed
manifest -- this module recovers the three things the hang seat needs:

* **correspondence points** -- the rows where the right edge of the left half
  and the left edge of the right half meet, together with the measurable seam
  offset and residual;
* **relative direction** -- the in-plane orientation the right half must have
  relative to the left half (0 = same-up; 180 = turned over) for the seam to
  join, detected from pixels alone;
* **approved public boundary** -- whether the joined opening may be put in
  front of the public: the opening the editor approved for public display, the
  signed spread hash it must reproduce, and the edition it belongs to.

A pairing is usable for the seam only when *all* gates hold.  In particular,
two halves with identical artwork but cut from **another fold run** do NOT
complete each other's seam: the pixel seam may line up perfectly, yet the
provenance gate (same folded sheet / same edition / same job) fails.  Same
edition name and same artwork are not enough -- the halves must come from the
same fold booklet.
"""

import hashlib
import json
import os

from .image import normalized_hash, save_png_file


class PairingRejected(Exception):
    """The two supplied halves cannot form one seam (carries a reason)."""


# --------------------------------------------------------------- seam geometry

_ORIENT_ROTS = (0, 2)          # a page in a bound book is upright or upside down
_SEAM_DY_RANGE = 6             # search range for a small vertical seam offset
_DEFAULT_TOL = 24              # per-channel largest colour distance counted "met"


def _seam_match(left, right, rot_cw, dy, tol):
    """Compare the left half's right edge with the right half's left edge.

    The right half is first turned by ``rot_cw`` quarter-turns (0 or 180 deg
    keep page dimensions); ``dy`` is the vertical offset between the edges.
    Returns correspondence statistics or None on a size mismatch."""
    rr = right.rot90_cw(rot_cw) if rot_cw else right
    if rr.w != left.w or rr.h != left.h:
        return None
    h = left.h
    points = []
    residuals = []
    for y in range(h):
        yy = y + dy
        if not (0 <= yy < rr.h):
            continue
        a = left.get(left.w - 1, y)
        b = rr.get(0, yy)
        d = max(abs(a[i] - b[i]) for i in range(3))
        if d <= tol:
            points.append(y)
            residuals.append(d)
    return {
        "rot_cw": rot_cw,
        "dy": dy,
        "coverage": len(points) / float(h),
        "points": points,
        "residual_max": max(residuals) if residuals else None,
        "residual_mean": (sum(residuals) / float(len(residuals))
                          if residuals else None),
    }


def detect_orientation(left, right, tol=_DEFAULT_TOL):
    """Pick the (quarter-turns, vertical offset) that best joins the seam."""
    best = None
    for rot in _ORIENT_ROTS:
        for dy in range(-_SEAM_DY_RANGE, _SEAM_DY_RANGE + 1):
            m = _seam_match(left, right, rot, dy, tol)
            if m is None:
                continue
            if best is None or m["coverage"] > best["coverage"]:
                best = m
    if best is None:
        raise PairingRejected("halves have incompatible page sizes")
    return best


# ----------------------------------------------------------------- provenance

def fold_run_key(provenance):
    """Identity of the physical fold run a half was read from.

    Two halves complete one seam only if cut from the *same* folded sheet.
    Binds job + edition + signature + the exact printed sheet (fingerprinted by
    its two side hashes).  Artwork alone is deliberately absent: identical
    pages copied from another run must not pass.
    """
    return "|".join([
        str(provenance["job"]),
        "ed%s" % provenance["edition"],
        "sig%s" % provenance["signature"],
        str(provenance["fold_run"]),
    ])


def _public_boundary_ok(left, right, left_prov, right_prov, public_allow):
    """Check the joined opening against the editor's public-display approval.

    Reproducing the signed spread hash is necessary but NOT sufficient: a right
    half with identical pixels copied from another fold run reproduces the
    same stitched hash, so the provenance gate above must also pass before
    anything may be shown publicly.
    """
    detail = {
        "scope": "opening",
        "left_pos": left_prov["position"],
        "right_pos": right_prov["position"],
        "seam_x": left.w,
        "public_span_px": left.w + right.w,
        "expected_job": public_allow["job"],
        "expected_edition": public_allow["edition"],
        "expected_sha256": public_allow["spread_sha256"],
        "stitched_sha256": None,
        "rights_ok": False,
        "hash_ok": False,
    }
    stitched = normalized_hash(left.hconcat(right))
    detail["stitched_sha256"] = stitched
    rights = (
        left_prov["job"] == public_allow["job"]
        and right_prov["job"] == public_allow["job"]
        and left_prov["edition"] == public_allow["edition"]
        and right_prov["edition"] == public_allow["edition"]
        and left_prov["position"] == public_allow["left"]
        and right_prov["position"] == public_allow["right"]
    )
    detail["rights_ok"] = rights
    detail["hash_ok"] = stitched == public_allow["spread_sha256"]
    detail["approved"] = bool(rights and detail["hash_ok"])
    return detail


def _fingerprint(bundle):
    body = json.dumps(bundle, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def recover_pair_evidence(left, right, left_prov, right_prov, public_allow,
                          out_dir, min_coverage=0.5, tol=_DEFAULT_TOL):
    """Recover the mounting basis for one opening read in the field.

    The two half images are written to ``out_dir`` and referenced by path (with
    their content hashes bound into the fingerprint).  ``usable`` is True only
    when the three independent gates all pass: same fold run, identity relative
    direction, and approved public boundary.  Any failure carries a specific
    reason so the decision record can say *which* measurement is missing.
    """
    orientation = detect_orientation(left, right, tol=tol)
    left_hash = normalized_hash(left)
    right_hash = normalized_hash(right)
    seam = {
        "orientation_detected": {
            "rot_cw": orientation["rot_cw"],
            "dy": orientation["dy"],
            "coverage": orientation["coverage"],
        },
        "correspondence_points": orientation["points"],
        "point_count": len(orientation["points"]),
        "seam_offset_px": abs(orientation["dy"]),
        "seam_offset_signed_px": orientation["dy"],
        "residual_max": orientation["residual_max"],
        "residual_mean": orientation["residual_mean"],
        "left_sha256": left_hash,
        "right_sha256": right_hash,
    }
    same_run = fold_run_key(left_prov) == fold_run_key(right_prov)
    provenance = {
        "left": dict(left_prov),
        "right": dict(right_prov),
        "same_fold_run": same_run,
        "left_run_key": fold_run_key(left_prov),
        "right_run_key": fold_run_key(right_prov),
    }
    public = _public_boundary_ok(left, right, left_prov, right_prov,
                                 public_allow)

    reasons = []
    if not same_run:
        reasons.append("halves come from different fold runs; the right half "
                       "cannot complete this left half's seam even if the "
                       "artwork is identical")
    if orientation["rot_cw"] != 0:
        reasons.append("right half is oriented %d degrees relative to the "
                       "left; the seam does not join"
                       % (orientation["rot_cw"] * 90))
    if orientation["coverage"] < min_coverage:
        reasons.append("seam correspondence covers only %.0f%% of the edge"
                       % (orientation["coverage"] * 100.0))
    if not public["approved"]:
        reasons.append("joined opening does not match the editor's public "
                       "display approval")

    os.makedirs(out_dir, exist_ok=True)
    lp = os.path.join(out_dir, "read-left.png")
    rp = os.path.join(out_dir, "read-right.png")
    save_png_file(left, lp)
    save_png_file(right, rp)

    bundle = {
        "kind": "opening",
        "page_dims": {"w": left.w, "h": left.h},
        "halves": {"left": os.path.abspath(lp), "right": os.path.abspath(rp),
                   "left_sha256": left_hash, "right_sha256": right_hash},
        "seam": seam,
        "provenance": provenance,
        "public_boundary": public,
        "usable": bool(not reasons),
        "reasons": reasons,
    }
    bundle["fingerprint"] = _fingerprint(
        {k: v for k, v in bundle.items() if k != "halves"})
    return bundle


def recover_single_evidence(img, prov, public_allow, out_dir):
    """Mounting basis for one approved page shown as a narrow figure.

    A single approved page needs no seam; it is usable for public display when
    the page belongs to the approved edition and its content is one the editor
    released for public view.
    """
    page_hash = normalized_hash(img)
    rights = (prov["job"] == public_allow["job"]
              and prov["edition"] == public_allow["edition"]
              and prov.get("public_page", False))
    detail = {
        "scope": "single",
        "position": prov["position"],
        "job": prov["job"],
        "edition": prov["edition"],
        "page_sha256": page_hash,
        "approved": bool(rights),
    }
    reasons = [] if rights else ["page is not released for public display "
                                 "in this edition"]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "read-single.png")
    save_png_file(img, path)
    bundle = {
        "kind": "single",
        "page_dims": {"w": img.w, "h": img.h},
        "halves": {"single": os.path.abspath(path), "sha256": page_hash},
        "provenance": {"single": dict(prov)},
        "public_boundary": detail,
        "usable": bool(not reasons),
        "reasons": reasons,
    }
    bundle["fingerprint"] = _fingerprint(
        {k: v for k, v in bundle.items() if k != "halves"})
    return bundle


def load_field_read(path):
    """Load a field-read record written by the isolated worktree runner."""
    with open(path) as f:
        return json.load(f)
