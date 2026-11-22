import re, pathlib
from app import visuals

HTML = (pathlib.Path(__file__).parent.parent / "app" / "static" / "index.html").read_text()


def test_client_spec_matches_server():
    m = re.search(r"anims: \{(.*?)\},\s*bodies:", HTML, re.S); assert m
    cl = {}
    for name, body in re.findall(r"(\w+): \{ (pri:[^}]*)\}", m.group(1)):
        cl[name] = {k: float(v) for k, v in re.findall(r"(\w+): ([\d.]+)", body)}
    assert set(cl) == set(visuals.ANIMS)
    for n, a in visuals.ANIMS.items():
        assert cl[n]["pri"] == a["pri"] and cl[n]["frames"] == a["frames"] and cl[n]["fps"] == a["fps"], n
        assert cl[n].get("dur") == a.get("dur"), n
        assert bool(cl[n]["loop"]) == bool(a["loop"]), n
    t = re.search(r"thresh: \{ walk: ([\d.]+), run: ([\d.]+), sprint: ([\d.]+) \}", HTML).groups()
    assert [float(x) for x in t] == [visuals.THRESH["walk"], visuals.THRESH["run"], visuals.THRESH["sprint"]]
