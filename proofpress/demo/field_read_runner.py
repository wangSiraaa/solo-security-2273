#!/usr/bin/env python3
"""Field-read runner -- meant to be copied into a *separate git worktree* that
holds the old (pre-feature) code and run there.

It uses only the old prooflib that ships in that worktree: it folds the real
delivered press sheets, cuts the contracted edges, inserts the insert leaves,
turns the leaves around the spine and reads what actually stands upright.  It
writes a neutral field-read record:

* for the approved opening, the two half images exactly as recovered from the
  press-sheet pixels (saved as PNG), plus where each half came from -- job,
  edition, signature, the printed sheet it was cut from (a fingerprint of that
  sheet's two sides), and its reading position;
* the same for a second fold run of the same edition/artwork, so a consumer can
  prove that identical artwork from another fold run is a *different* physical
  booklet;
* a single approved page usable as a narrow figure.

Nothing here consults the wall policy or the mount design -- it only reports
what the old reader physically recovered.

Usage:  python3 field_read_runner.py <worktree_proofpress_dir> <out_json>
"""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _fingerprint_sheet(paths):
    h = hashlib.sha256()
    for p in paths:
        with open(p, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def _sig_for_position(manifest, pos):
    for sig in manifest["signatures"]:
        seq_positions = set(sig["positions"])
        for ins in sig.get("inserts", []):
            seq_positions |= set(ins["positions"])
        if pos in seq_positions:
            return sig["id"]
    raise KeyError("position %d not in any signature" % pos)


def _assemble_sigs(index):
    sigs = []
    for sig_entry in index["signatures"]:
        main_sheet = sig_entry["sheets"][0]
        inserts = [{"after_leaf": ins["after_leaf"],
                    "sheet": ins["sheets"][0]}
                   for ins in sig_entry["inserts"]]
        sigs.append({"main": main_sheet, "inserts": inserts,
                     "id": sig_entry["id"]})
    return sigs


def _remap_index(index, base):
    """Committed output indexes embed absolute paths from wherever they were
    first produced.  Re-base every path under demo/out onto this worktree's
    own base so the read runs against *this* worktree's sheet files."""
    marker = os.sep + "demo" + os.sep + "out" + os.sep

    def rebase(p):
        if p is None:
            return None
        i = p.find(marker)
        if i < 0:
            return p
        rel = p[i + len(marker):]
        return os.path.join(base, rel)

    for sig in index["signatures"]:
        for sh in sig["sheets"]:
            sh["front"] = rebase(sh["front"])
            sh["back"] = rebase(sh["back"])
        for ins in sig.get("inserts", []):
            for sh in ins["sheets"]:
                sh["front"] = rebase(sh["front"])
                sh["back"] = rebase(sh["back"])
    if index.get("pdf"):
        index["pdf"] = rebase(index["pdf"])
    return index


def read_run(proofpress_dir, base, out_dir, label, output_index_path,
             contract_path, manifest_path, page_dir):
    sys.path.insert(0, proofpress_dir)
    from prooflib import foldcheck
    from prooflib.image import load_png_file, normalized_hash, save_png_file

    with open(manifest_path) as f:
        manifest = json.load(f)
    with open(contract_path) as f:
        contract = json.load(f)
    with open(output_index_path) as f:
        index = _remap_index(json.load(f), base)

    approved_imgs = {}
    for name in sorted(os.listdir(page_dir)):
        if name.endswith(".png"):
            img = load_png_file(os.path.join(page_dir, name))
            approved_imgs[normalized_hash(img)] = img
    dims = {(im.w, im.h) for im in approved_imgs.values()}
    if len(dims) != 1:
        raise SystemExit("unexpected heterogeneous page sizes: %r" % dims)
    page_w, page_h = next(iter(dims))

    sigs = _assemble_sigs(index)
    (read_hashes, read_images), openings = foldcheck._read_book(
        sigs, manifest["binding_direction"], contract.get("cuts", []),
        page_w, page_h, approved_imgs)

    # which physical sheet each signature was printed on (the fold run)
    sig_sheet = {}
    for sig_entry in index["signatures"]:
        sh = sig_entry["sheets"][0]
        sig_sheet[sig_entry["id"]] = _fingerprint_sheet([sh["front"], sh["back"]])

    os.makedirs(out_dir, exist_ok=True)

    def opening_for(pos_l, pos_r):
        hl = manifest["page_order"][pos_l - 1]
        hr = manifest["page_order"][pos_r - 1]
        for (lh, limg), (rh, rimg) in openings:
            if lh == hl and rh == hr:
                return limg, rimg
        raise SystemExit("opening %d,%d not recovered" % (pos_l, pos_r))

    def prov(pos, run_label):
        sig = _sig_for_position(manifest, pos)
        return {
            "job": manifest["job"],
            "edition": manifest["edition"],
            "signature": sig,
            "fold_run": sig_sheet[sig],
            "position": pos,
            "run_label": run_label,
        }

    limg, rimg = opening_for(10, 11)
    lpath = os.path.join(out_dir, "%s-left-p10.png" % label)
    rpath = os.path.join(out_dir, "%s-right-p11.png" % label)
    save_png_file(limg, lpath)
    save_png_file(rimg, rpath)

    # a public single page (position 1)
    single_img = read_images[0]
    spath = os.path.join(out_dir, "%s-single-p01.png" % label)
    save_png_file(single_img, spath)

    return {
        "runner": "old-code field read",
        "run_label": label,
        "binding_direction": manifest["binding_direction"],
        "order_matches_manifest": read_hashes
        == list(manifest["page_order"]),
        "opening": {
            "left": prov(10, label), "right": prov(11, label),
            "left_png": os.path.abspath(lpath),
            "right_png": os.path.abspath(rpath),
            "left_sha256": normalized_hash(limg),
            "right_sha256": normalized_hash(rimg),
        },
        "single": {
            "prov": prov(1, label),
            "png": os.path.abspath(spath),
            "sha256": normalized_hash(single_img),
        },
        "page_dims": {"w": page_w, "h": page_h},
    }


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: field_read_runner.py <proofpress_dir> <out>")
    proofpress = sys.argv[1]
    out_json = sys.argv[2]
    base = os.path.join(proofpress, "demo", "out")
    shop = os.path.join(base, "shopA")
    out_root = os.path.join(os.path.dirname(out_json), "field_images")
    page_dir = os.path.join(base, "sender", "pages")
    manifest_path = os.path.join(base, "sender", "outbox",
                                 "job-117-ed2.eml.manifest.json")

    main_run = read_run(
        proofpress, base, out_root, "main",
        os.path.join(shop, "out", "01-ed2-via-gatewayA", "output_index.json"),
        os.path.join(shop, "contracts", "A.json"),
        manifest_path, page_dir)
    # same edition, same artwork, but a *different fold run* (other contract)
    other_run = read_run(
        proofpress, base, out_root, "other",
        os.path.join(shop, "out", "contract-switch-B2", "output_index.json"),
        os.path.join(shop, "contracts", "B2.json"),
        manifest_path, page_dir)

    doc = {"source": "isolated old-code worktree", "runs": {
        "main": main_run, "other_run": other_run}}
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    with open(out_json, "w") as f:
        json.dump(doc, f, indent=1)
    print("field read written:", out_json)


if __name__ == "__main__":
    main()
