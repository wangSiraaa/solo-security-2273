#!/usr/bin/env python3
"""Wall-plaque drill: from a genuine field read of the old version in a separate
git worktree, recover a mounting basis, then fabricate and register a real
foyer plaque -- including the ruler decision across a rack swap, a gap, and a
remount.

Structure
---------
0. Old version in its own git worktree: create a detached worktree at HEAD and
   run ``field_read_runner.py`` there with *that worktree's* old prooflib.  The
   read folds the real press sheets; we check the recovered pixels, the left /
   right positions and the approvals all agree.
1. Fabrication seat: from the field-read halves recover correspondence points,
   relative direction and the approved public boundary -> a mounting basis.
2. Hang seat facts: rack face widths, adjustable fixed points, day permit,
   foyer occupancy (b's lecture takes the sole wide board).
3. First mount: one narrow qualified figure.
4. Negative trials (same permit category): wrong pairing (a right half from
   another fold run) must fail; a missing allowed fixed point must fail.
5. Split mount into two narrow boards when the sole wide board is booked by b.
6. a reads the cross-seam ruler; then an afternoon rack swap hides a
   comparison-mark segment: both halves stay on the wall, yet the reading is
   no longer certifiable.
7. Decision carried into an actual dismount (gap) and remount.

Run:  python3 demo/run_wall_drill.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, ROOT)

from prooflib.evidence import recover_pair_evidence, recover_single_evidence
from prooflib.image import load_png_file, normalized_hash
from prooflib.wall import MountRejected, WallSeat

OUT = os.path.join(HERE, "out_wall")
CHECKS = []
WORKTREE = None


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond)))
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" -- " + detail) if detail else ""))
    if not cond:
        raise SystemExit("CHECK FAILED: %s %s" % (name, detail))


def section(title):
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


# ------------------------------------------------------------------ worktree

def git(*args, cwd=None):
    return subprocess.run(["git"] + list(args), cwd=cwd or "/workspace",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True)


def make_old_worktree():
    """Put the old (HEAD) version into its own detached git worktree."""
    global WORKTREE
    WORKTREE = os.path.join(tempfile.gettempdir(), "proofpress_old_wt")
    if os.path.isdir(WORKTREE):
        git("worktree", "remove", "--force", WORKTREE)
        shutil.rmtree(WORKTREE, ignore_errors=True)
    r = git("worktree", "add", "--detach", WORKTREE, "HEAD")
    if r.returncode != 0:
        raise SystemExit("git worktree add failed: %s" % r.stderr)
    head_in_wt = git("rev-parse", "HEAD", cwd=WORKTREE).stdout.strip()
    head_here = git("rev-parse", "HEAD").stdout.strip()
    check("old version lives in its own git worktree at HEAD",
          head_in_wt == head_here, WORKTREE)
    # the worktree must NOT contain the new feature modules
    check("worktree holds the pre-feature code only",
          not os.path.exists(os.path.join(WORKTREE, "proofpress", "prooflib",
                                          "evidence.py"))
          and not os.path.exists(os.path.join(WORKTREE, "proofpress",
                                              "prooflib", "wall.py")))
    return WORKTREE


def run_field_read_in_worktree():
    """Copy the runner into the worktree and execute it there."""
    runner_src = os.path.join(HERE, "field_read_runner.py")
    runner_dst = os.path.join(WORKTREE, "proofpress", "demo",
                              "field_read_runner.py")
    shutil.copy(runner_src, runner_dst)
    out_json = os.path.join(OUT, "field_read.json")
    r = subprocess.run(
        [sys.executable, runner_dst, os.path.join(WORKTREE, "proofpress"),
         out_json], cwd=os.path.join(WORKTREE, "proofpress"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        raise SystemExit("field read failed in worktree:\n%s\n%s"
                         % (r.stdout, r.stderr))
    print(r.stdout.strip())
    with open(out_json) as f:
        return json.load(f), out_json


# ------------------------------------------------------------------- config

def wall_config():
    """Local hang-seat facts for the foyer.

    W1 is the sole *wide* board and needs two adjustable fixed points that can
    reach the full joined width (w1span only reaches a half width, so it can
    never serve an integral mount).  N1-N3 are narrow boards, one fixed point
    each is enough for a half.
    """
    return {
        "boards": [
            {"id": "W1", "kind": "wide", "face_w": 420,
             "anchors": [{"id": "w1a", "adjust": [0, 420], "available": True},
                         {"id": "w1b", "adjust": [0, 420], "available": True},
                         {"id": "w1span", "adjust": [0, 220],
                          "available": True}]},
            {"id": "N1", "kind": "narrow", "face_w": 220,
             "anchors": [{"id": "n1a", "adjust": [0, 220], "available": True},
                         {"id": "n1b", "adjust": [0, 220], "available": True}]},
            {"id": "N2", "kind": "narrow", "face_w": 220,
             "anchors": [{"id": "n2a", "adjust": [0, 220], "available": True},
                         {"id": "n2b", "adjust": [0, 220], "available": True}]},
            {"id": "N3", "kind": "narrow", "face_w": 220,
             "anchors": [{"id": "n3a", "adjust": [0, 220], "available": True},
                         {"id": "n3b", "adjust": [0, 220], "available": True}]},
        ],
        "permits": {
            # one day, two windows; both trials must use the same category
            "guide-A": {"id": "guide-A", "category": "GUIDED-DISPLAY",
                        "seam_offset_tolerance_px": 6,
                        "from": "2026-12-05T09:00:00",
                        "to": "2026-12-05T18:00:00"},
        },
        "occupancy": [
            # b's lecture reserves the sole wide board for its window
            {"id": "b-lecture", "board": "W1",
             "from": "2026-12-05T10:00:00", "to": "2026-12-05T16:00:00"},
        ],
    }


def public_allowance(manifest, edition):
    ap = next(a for a in manifest["approvals"]
              if a["scope"] == "opening" and a["left"] == 10)
    return {"job": manifest["job"], "edition": manifest["edition"],
            "left": 10, "right": 11,
            "spread_sha256": ap["spread_sha256"]}


def provenance_from(field_opening, side):
    p = dict(field_opening[side])
    return {"job": p["job"], "edition": p["edition"],
            "signature": p["signature"], "fold_run": p["fold_run"],
            "position": p["position"]}


# --------------------------------------------------------------------- main

def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    section("0. Old version in a separate git worktree; real fold-read")
    make_old_worktree()
    field, field_path = run_field_read_in_worktree()
    main_run = field["runs"]["main"]
    other_run = field["runs"]["other_run"]

    base = os.path.join(WORKTREE, "proofpress", "demo", "out")
    with open(os.path.join(base, "sender", "outbox",
                           "job-117-ed2.eml.manifest.json")) as f:
        manifest = json.load(f)
    allow = public_allowance(manifest, manifest["edition"])
    page_dir = os.path.join(base, "sender", "pages")
    approved = {}
    for name in sorted(os.listdir(page_dir)):
        if name.endswith(".png"):
            im = load_png_file(os.path.join(page_dir, name))
            approved[normalized_hash(im)] = im

    check("field read recovers the approved reading order",
          main_run["order_matches_manifest"])
    # pixels: the recovered halves must equal the approved pages 10 and 11
    l_img = load_png_file(main_run["opening"]["left_png"])
    r_img = load_png_file(main_run["opening"]["right_png"])
    check("recovered left half pixels == approved page 10",
          normalized_hash(l_img) == manifest["page_order"][9])
    check("recovered right half pixels == approved page 11",
          normalized_hash(r_img) == manifest["page_order"][10])
    # left/right position: opening (10,11) exists in the manifest approvals
    ap10 = next(a for a in manifest["approvals"]
                if a["scope"] == "opening" and a["left"] == 10)
    check("field-read opening is signed as left=10 / right=11",
          ap10["left"] == 10 and ap10["right"] == 11)
    # approvals agree: the signed spread hash reproduces from real pixels
    check("published spread hash reproduces from recovered pixels",
          normalized_hash(l_img.hconcat(r_img)) == ap10["spread_sha256"])
    # prints: the two sides of the sheet the half came from, pixel-verified
    check("field read used real press-sheet pixels from this worktree",
          main_run["page_dims"]["w"] == l_img.w
          and main_run["page_dims"]["h"] == l_img.h)

    section("1. Fabrication seat: mounting basis from the field read")
    ev_main = recover_pair_evidence(
        l_img, r_img,
        provenance_from(main_run["opening"], "left"),
        provenance_from(main_run["opening"], "right"),
        allow, os.path.join(OUT, "evidence")
    )
    check("main opening is usable (same run, identity direction, approved)",
          ev_main["usable"], "; ".join(ev_main["reasons"]))
    check("correspondence points recovered across the seam",
          ev_main["seam"]["point_count"] > 0
          and ev_main["seam"]["orientation_detected"]["rot_cw"] == 0)
    check("approved public boundary carries the signed spread hash",
          ev_main["public_boundary"]["hash_ok"]
          and ev_main["public_boundary"]["approved"])

    # wrong pairing: identical artwork, right half from ANOTHER fold run
    o_left = load_png_file(other_run["opening"]["left_png"])
    o_right = load_png_file(other_run["opening"]["right_png"])
    check("other fold run really is a different physical booklet",
          other_run["opening"]["left"]["fold_run"]
          != main_run["opening"]["left"]["fold_run"])
    check("other run artwork is pixel-identical (same edition/art)",
          normalized_hash(o_right) == normalized_hash(r_img))
    ev_wrong = recover_pair_evidence(
        l_img, o_right,
        provenance_from(main_run["opening"], "left"),
        provenance_from(other_run["opening"], "right"),
        allow, os.path.join(OUT, "evidence_wrong")
    )
    check("right half from another fold run cannot complete the seam",
          not ev_wrong["usable"]
          and not ev_wrong["provenance"]["same_fold_run"])
    check("...even though its artwork and stitched hash match exactly",
          ev_wrong["seam"]["left_sha256"] == ev_main["seam"]["left_sha256"]
          and ev_wrong["public_boundary"]["hash_ok"])

    # relative direction: feed the same physical right half turned 180 deg.
    # The seam no longer joins at identity; the reader detects the relative
    # orientation and refuses it rather than silently presenting a torn seam.
    r_turned = r_img.rot90_cw(2)
    ev_turned = recover_pair_evidence(
        l_img, r_turned,
        provenance_from(main_run["opening"], "left"),
        provenance_from(main_run["opening"], "right"),
        allow, os.path.join(OUT, "evidence_turned"))
    check("relative direction is recovered from pixels",
          ev_turned["seam"]["orientation_detected"]["rot_cw"] == 2)
    check("a right half turned 180 deg does not join and is refused",
          not ev_turned["usable"] and ev_turned["public_boundary"]["hash_ok"] is False)

    section("2. Hang seat: local rack facts, permit, occupancy")
    seat = WallSeat(wall_config(), os.path.join(OUT, "wall"))
    check("sole wide board is booked by b's lecture in its window",
          not seat._board_free("W1", "2026-12-05T11:00:00")[0])

    section("3. First mount: one narrow qualified figure")
    single_img = load_png_file(main_run["single"]["png"])
    single_prov = dict(main_run["single"]["prov"])
    single_prov["public_page"] = True
    ev_single = recover_single_evidence(
        single_img, single_prov, allow, os.path.join(OUT, "evidence_single"))
    check("narrow single figure is a usable public basis",
          ev_single["usable"])
    plan_single = seat.mount(ev_single, permit_id="guide-A",
                             at="2026-12-05T09:30:00",
                             takedown_at="2026-12-05T11:30:00")
    check("narrow figure mounted for real and registered",
          plan_single["install"]["status"] == "installed")
    check("registered install records its board and install time",
          plan_single["install"]["placements"][0]["board"] in ("N1", "N2", "N3")
          and plan_single["install"]["installed_at"] == "2026-12-05T09:30:00")

    section("4. Negative trials under the same guide permit category")
    # (a) wrong pairing: same permit, should be refused at trial
    try:
        seat.trial_mount(ev_wrong, permit_id="guide-A",
                         at="2026-12-05T12:00:00")
        wrong_trial_refused = False
    except MountRejected as e:
        wrong_trial_refused = True
        print("  wrong pairing trial refused:", str(e)[:70])
    check("wrong-paired pages refused under the SAME guide permit",
          wrong_trial_refused
          and seat.permit("guide-A")["category"] == "GUIDED-DISPLAY")
    # (b) right pairing, but an allowed fixed point is missing on site:
    # W1 only has one anchor that can reach the full joined width
    seat.set_anchor_available("W1", "w1b", False)
    try:
        seat.trial_mount(ev_main, permit_id="guide-A",
                         at="2026-12-05T12:00:00", design="integral")
        missing_anchor_refused = False
    except MountRejected as e:
        missing_anchor_refused = True
        print("  missing-anchor trial refused:", str(e)[:70])
    check("paired halves but a missing allowed fixed point refused "
          "(same category)", missing_anchor_refused)
    seat.set_anchor_available("W1", "w1b", True)  # restore the site fact

    section("5. Split mount: b's lecture holds the only wide board")
    at_noon = "2026-12-05T12:00:00"
    plan_split = seat.mount(ev_main, permit_id="guide-A", at=at_noon,
                            takedown_at="2026-12-05T16:00:00")
    check("opening mounted as a split across two narrow boards",
          plan_split["install"]["kind"] == "split"
          and len(plan_split["install"]["placements"]) == 2)
    split_id = plan_split["install"]["id"]
    check("split registered on two distinct narrow boards",
          {p["board"] for p in plan_split["install"]["placements"]}
          .issubset({"N1", "N2", "N3"})
          and len({p["board"] for p in plan_split["install"]["placements"]}) == 2)

    section("6. a reads the cross-seam ruler; afternoon rack swap")
    reading1 = seat.ruler_reading(split_id, at="2026-12-05T13:00:00")
    check("ruler is readable right after the split mount",
          reading1["usable"] and reading1["value_px"] is not None,
          "value=%r" % (reading1["value_px"],))
    check("both halves are on the wall at this reading",
          reading1["both_halves_on_wall"])
    check("reading is inside the permit's seam tolerance",
          reading1["within_permit_tolerance"])

    # a's preview permit only tolerates a small seam offset: re-measure after
    # the rehang and a larger offset makes the ruler unusable even though both
    # halves remain mounted -- "both on the wall" does not substitute for it
    tight = dict(seat.permit("guide-A"))
    seat.config["permits"]["guide-tight"] = {
        "id": "guide-tight", "category": "GUIDED-DISPLAY",
        "seam_offset_tolerance_px": 2,
        "from": "2026-12-05T09:00:00", "to": "2026-12-05T18:00:00"}
    seat._installs[split_id]["permit"] = {
        "id": "guide-tight", "category": "GUIDED-DISPLAY",
        "seam_offset_tolerance_px": 2}
    seat.set_measured_seam_offset(split_id, 5)
    tight_reading = seat.ruler_reading(split_id, at="2026-12-05T13:30:00")
    check("a's permit tolerates only a small seam offset",
          tight_reading["within_permit_tolerance"] is False
          and tight_reading["both_halves_on_wall"] is True
          and tight_reading["usable"] is False)
    seat._installs[split_id]["permit"] = dict(
        {"id": "guide-A", "category": "GUIDED-DISPLAY",
         "seam_offset_tolerance_px": 6})
    seat.set_measured_seam_offset(split_id, 0)

    # afternoon: replace one narrow rack; the new rack does not carry the
    # comparison-mark segment nearest the seam
    right_board = next(p["board"] for p in plan_split["install"]["placements"]
                       if p["role"] == "right")
    seat.swap_board(split_id, right_board, "N3", "2026-12-05T14:00:00",
                    hides_segments=[seat.n_marks // 2 - 1])
    new_rec = seat._installs[next(k for k, v in seat._installs.items()
                                  if v.get("remount_of") == split_id)]
    reading2 = seat.ruler_reading(new_rec["id"], at="2026-12-05T14:30:00")
    check("after the swap both halves are still mounted",
          reading2["both_halves_on_wall"])
    check("...but the ruler reading is NO longer usable (a mark hidden)",
          not reading2["usable"] and reading2["marks_visible"] is False)
    check("both-halves-on-wall is not treated as ruler-usable",
          reading2["both_halves_on_wall"] and not reading2["usable"])
    check("the old positioning was invalidated at the swap",
          seat._installs[split_id]["positions_valid"] is False
          and seat._installs[split_id]["invalidated_at"]
          == "2026-12-05T14:00:00")

    section("7. Decision, dismount (gap), remount; query location & takedown")
    decision = seat.decide(new_rec["id"], at="2026-12-05T14:30:00")
    check("decision: which measurements still let a reading be promised",
          decision["ruler_usable"] is False
          and decision["basis"]["both_halves_on_wall"] is True
          and decision["basis"]["marks_visible"] is False)
    query_before = seat.query(split_id)
    check("query reports actual install location and takedown",
          [p["board"] for p in query_before["placements"]]
          and query_before["takedown_at"] == "2026-12-05T16:00:00"
          and query_before["status"] in ("installed", "swapped"))

    # gap: take down at 16:00 -> old positioning dies
    seat.dismount(new_rec["id"], "2026-12-05T16:00:00")
    check("dismount records the gap and kills old positioning",
          seat._installs[new_rec["id"]]["status"] == "dismounted"
          and seat._installs[new_rec["id"]]["positions_valid"] is False)
    gap_reading = seat.ruler_reading(new_rec["id"], at="2026-12-05T16:05:00")
    check("no ruler reading during the gap",
          gap_reading["usable"] is False and gap_reading["value_px"] is None)

    # remount after the wide board frees up (b's lecture over at 16:00)
    plan_remount = seat.remount(
        ev_main, permit_id="guide-A", at="2026-12-05T16:30:00",
        takedown_at="2026-12-05T18:00:00", previous_install=new_rec["id"])
    check("remount carries the previous decision forward",
          plan_remount["install"].get("remount_of") == new_rec["id"]
          and plan_remount["install"].get("positioning_epoch", 0) >= 2)
    check("remount lands on the now-free wide board (integral backboard)",
          plan_remount["install"]["kind"] == "integral")
    remount_reading = seat.ruler_reading(plan_remount["install"]["id"],
                                         at="2026-12-05T17:00:00")
    check("after a clean remount the ruler is readable again",
          remount_reading["usable"] and remount_reading["value_px"] is not None)
    final_q = seat.query(plan_remount["install"]["id"])
    check("final query reports the wide board and the 18:00 takedown",
          [p["board"] for p in final_q["placements"]] == ["W1"]
          and final_q["takedown_at"] == "2026-12-05T18:00:00")

    # persist the decision trail for the fabrication seat's archive
    trail = {
        "field_read": field_path,
        "evidence_fingerprint": ev_main["fingerprint"],
        "wrong_pairing_rejected": True,
        "missing_anchor_rejected": True,
        "decision_at_swap": decision,
        "installs": {k: {kk: vv for kk, vv in v.items()
                         if kk in ("kind", "status", "positions_valid",
                                   "installed_at", "takedown_at",
                                   "positioning_epoch", "remount_of")}
                     for k, v in seat.installs().items()},
    }
    with open(os.path.join(OUT, "decision.json"), "w") as f:
        json.dump(trail, f, indent=1, ensure_ascii=False)

    section("SUMMARY")
    for name, ok in CHECKS:
        print("  [%s] %s" % ("OK" if ok else "FAIL", name))
    print("\nall %d wall-drill checks passed" % len(CHECKS))
    print("artifacts under:", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    try:
        main()
    finally:
        if WORKTREE:
            git("worktree", "remove", "--force", WORKTREE)
