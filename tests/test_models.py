from boxscore.models import BatterLine, PlateAppearance, format_rate, team_totals


def test_format_rate():
    assert format_rate(0.5) == ".500"
    assert format_rate(1.036) == "1.036"
    assert format_rate(0.0) == ".000"


def test_team_totals():
    t = team_totals([BatterLine(ab=4, h=1, k=3, lob=1), BatterLine(ab=3, h=2, bb=1)])
    assert (t.ab, t.h, t.bb, t.k, t.lob) == (7, 3, 1, 3, 1)
    assert format_rate(t.avg) == ".429"


def test_set_result_defaults():
    p = PlateAppearance()
    p.set_result("2B")
    assert p.reached == 2 and p.outs == 0 and p.is_hit
    p.set_result("DP")
    assert p.reached == 0 and p.outs == 1 and p.batter_out  # el del corredor, aparte
    p.set_result("HR")
    assert p.scored and p.rbi == 1
    p.set_result("BB")
    p.out_on_base = True
    assert p.outs == 1 and not p.on_base
