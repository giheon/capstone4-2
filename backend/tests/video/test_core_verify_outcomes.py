"""What the output check does with what it finds (design 41): the exposure check can be turned off by the
profile, a quality miss gets one more render inside the node, and a local defect that stays completes the case
with a warning. The quality numbers are scripted by wrapping verify.measure; everything else runs."""
import pytest

from privframe.core.infra.fixture import Fixture
from privframe.core.video.output import verify as V

from tests.conftest import manager_for


def run(settings, clip, *, parts=None, leak_rounds=0):
    manager = manager_for(settings, fixture=Fixture(leak_rounds=leak_rounds), parts=parts)
    case = manager.create(clip, "clip.mp4", autopilot=True, autopilot_answers={"purpose.publication_scope": "public"})
    status = manager.wait(case, timeout=120)
    state = manager.state(case)
    renders = sum(1 for e in case.events if e["kind"] == "node.start" and e["node"] == "render_original")
    manager.close()
    return status, state, renders, case


def row(state, check):
    return next(r for r in state["verification"] if r["check"] == check)


def notes(case, channel):
    return [e["summary"] for e in case.events if e["kind"] == "state" and e.get("channel") == channel]


@pytest.fixture
def scripted_quality(monkeypatch):
    """Each call of verify.measure takes the next entry: None keeps the real result, a list of (frame, area)
    makes the quality row miss the minimums on those frames (the verdict then follows verify's own rule)."""
    plan: list[list[tuple[int, float]] | None] = []
    calls: list[str] = []
    real = V.measure

    def measure(meta, output, regions, **kwargs):
        calls.append(str(output))
        result = real(meta, output, regions, **kwargs)
        defects = plan.pop(0) if plan else None
        if defects is None:
            return result
        frames = V._Frames(time_base=(1, 1), pts=([], []), comparable=None, psnr=[30.0] * len(defects) + [45.0], ssim=[0.99], ssim_split=(0, 1),
                           modified=0, hdr=({}, {}), defects=defects)  # fmt: skip
        quality = V._row_quality(frames, V.Thresholds())
        rows = [quality if r.check == V.QUALITY_CHECK else r for r in result.rows]
        return V.Verification(rows=rows, defects=defects, comparable=True, leaks=result.leaks)

    monkeypatch.setattr(V, "measure", measure)
    return plan, calls


def test_with_the_check_off_a_leak_is_not_looked_for_and_nothing_is_repaired(workspace):
    settings, clip = workspace
    status, state, renders, case = run(settings, clip, parts={"verify.reidentify": "off"}, leak_rounds=1)
    assert status == "COMPLETED" and renders == 1 and state.get("repair_rounds", 0) == 0
    scan = row(state, V.SCAN_CHECK)
    assert (scan["verdict"], scan["output"]) == ("info", "실시 안 함 (이 설정에서 끔)")
    assert not notes(case, "repairs") and "warnings" not in case.detail


def test_with_the_check_on_the_same_leak_is_repaired_as_before(workspace):
    settings, clip = workspace
    status, state, renders, _ = run(settings, clip, parts={"verify.reidentify": "repair"}, leak_rounds=1)
    assert status == "COMPLETED" and renders == 2 and state["repair_rounds"] == 1


def test_a_stripe_that_a_second_render_does_not_have_is_replaced_by_it(workspace, scripted_quality):
    plan, calls = scripted_quality
    plan += [[(3, 0.0036)], None]  # the first output has a stripe, the second render is clean
    settings, clip = workspace
    status, state, renders, case = run(settings, clip)
    assert status == "COMPLETED" and renders == 1 and len(calls) == 2
    assert calls[1].endswith(".retry.mp4") and calls[0] == state["output"]["path"]
    quality = row(state, V.QUALITY_CHECK)
    assert quality["verdict"] == "pass" and "다시 렌더한 출력을 씀" in quality["note"]
    assert "warnings" not in case.detail and "error" not in case.detail
    output = case.dir / "output"
    assert [p.name for p in output.iterdir()] == ["clip.privframe.mp4"]  # the second render took the first one's place
    assert notes(case, "verification_retry") and "다시 렌더한 출력을 씀" in notes(case, "verification_retry")[0]


def test_a_local_defect_that_stays_completes_the_case_with_a_warning(workspace, scripted_quality):
    plan, _ = scripted_quality
    plan += [[(3, 0.0036)], [(5, 0.002), (6, 0.002)]]  # both local; the first has fewer frames and is kept
    settings, clip = workspace
    status, state, _, case = run(settings, clip)
    assert status == "COMPLETED"
    quality = row(state, V.QUALITY_CHECK)
    assert quality["verdict"] == "warn" and "첫 출력을 씀" in quality["note"] and "(3)" in quality["note"]
    assert case.detail["warnings"] == [V.QUALITY_CHECK] and "error" not in case.detail
    assert [p.name for p in (case.dir / "output").iterdir()] == ["clip.privframe.mp4"]  # the second render is gone
    report = state["report"]  # the report carries the warning row as it is
    assert [r["verdict"] for r in report["verification"] if r["check"] == V.QUALITY_CHECK] == ["warn"]
    assert "<td>경고</td>" in (case.dir / "report.html").read_text(encoding="utf-8")


def test_damage_beyond_the_local_limit_still_fails_the_case(workspace, scripted_quality):
    plan, _ = scripted_quality
    plan += [[(3, 0.05)], [(i, 0.002) for i in range(5)]]  # too wide, then too many frames
    settings, clip = workspace
    status, state, _, case = run(settings, clip)
    assert status == "FAILED" and row(state, V.QUALITY_CHECK)["verdict"] == "fail"
    assert V.QUALITY_CHECK in case.detail["error"]


def test_a_second_render_that_breaks_leaves_the_first_output_and_its_verification(workspace, scripted_quality, monkeypatch):
    from privframe.core.video.output import render as R

    plan, calls = scripted_quality
    plan += [[(3, 0.0036)]]
    real = R.render

    def render(meta, output, regions, encoder, **kwargs):
        if str(output).endswith(".retry.mp4"):
            raise RuntimeError("encoder gone")
        return real(meta, output, regions, encoder, **kwargs)

    monkeypatch.setattr(R, "render", render)
    settings, clip = workspace
    status, state, _, case = run(settings, clip)
    assert status == "COMPLETED" and len(calls) == 1
    assert row(state, V.QUALITY_CHECK)["verdict"] == "warn" and case.detail["warnings"] == [V.QUALITY_CHECK]
    assert "다시 렌더하지 못해 첫 출력을 씀: encoder gone" in notes(case, "verification_retry")[0]
    assert [p.name for p in (case.dir / "output").iterdir()] == ["clip.privframe.mp4"]


def test_the_renderer_draws_the_regions_as_recorded(workspace, monkeypatch):
    """regions.json keeps coordinates to 0.1 px, and the output check draws the mosaic again from the file, so the
    renderer must be given exactly those regions. A short side of 140.01 gets 26-pixel blocks and 140.0 gets 24:
    drawn unrounded, the check judging each region on its own found the mosaic it expects nowhere (design 41,
    stage 2, R03 D-3)."""
    from privframe.core.video.geometry import Region, regions_from_json
    from privframe.core.video.output import nodes
    from privframe.core.video.output import render as R

    real_build, real_render, given = nodes.build_regions, R.render, []

    def at_a_block_boundary(*args, **kwargs):
        return {frame: [Region(r.x + 0.04, r.y, 140.01, 140.01, r.shape, r.ref, r.strength) for r in items] for frame, items in real_build(*args, **kwargs).items()}

    def render(meta, output, regions, *args, **kwargs):
        given.append(regions)
        return real_render(meta, output, regions, *args, **kwargs)

    monkeypatch.setattr(nodes, "build_regions", at_a_block_boundary)
    monkeypatch.setattr(R, "render", render)
    settings, clip = workspace
    status, state, _, case = run(settings, clip)
    assert status == "COMPLETED" and row(state, "모자이크 적용 (전체 프레임)")["verdict"] == "pass"
    recorded = regions_from_json(__import__("json").loads((case.dir / "regions.json").read_text(encoding="utf-8")))
    assert given and all(regions == recorded for regions in given)  # the very values on record, 140.0 and not 140.01
    assert {r.w for items in recorded.values() for r in items} == {140.0}
