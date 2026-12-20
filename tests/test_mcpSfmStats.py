"""
meshroom_get_sfm_stats, with a fake pyalicevision reading JSON files: the real one is only in AliceVision's environment.
"""
import json
import os

import pytest

from meshroom.core import desc
from meshroom.core.graph import Graph
from meshroom.mcp import execution
from meshroom.mcp.tools import Session
from tests.utils import registeredNodeTypes

FAKE_SFMDATA = '''
import json


class Item:
    def __init__(self, **values):
        self.__dict__.update(values)

    def getImageInfo(self):
        return self

    def getImagePath(self):
        return self.image

    def getIntrinsicId(self):
        return self.intrinsic

    def getMapObservations(self):
        return dict.fromkeys(self.viewIds)

    def getTypeStr(self):
        return self.type


class SfMData:
    def getViews(self):
        return {int(k): Item(**v) for k, v in self.content["views"].items()}

    def getLandmarks(self):
        return {i: Item(viewIds=viewIds) for i, viewIds in enumerate(self.content["landmarks"])}

    def getIntrinsics(self):
        return {int(k): Item(type=t) for k, t in self.content["intrinsics"].items()}

    def getPoses(self):
        return [v for v in self.content["views"].values() if v["reconstructed"]]

    def getRigs(self):
        return []

    def isPoseAndIntrinsicDefined(self, view):
        return view.reconstructed
'''

FAKE_SFMDATAIO = '''
import json
import time

ALL = 0


def load(data, path, flags):
    print("[trace] a log line of the bindings on stdout")
    if "slow" in path:
        time.sleep(30)
    if "broken" in path:
        return False
    with open(path) as f:
        data.content = json.load(f)
    return True
'''

CONTENT = {
    "views": {"1": {"image": "a.jpg", "intrinsic": 7, "reconstructed": True},
              "2": {"image": "b.jpg", "intrinsic": 7, "reconstructed": False},
              "3": {"image": "c.jpg", "intrinsic": 7, "reconstructed": True}},
    "landmarks": [[1, 3], [1, 3], [1], [3, 1]],
    "intrinsics": {"7": "pinhole"},
}


class SfmWriter(desc.Node):
    inputs = []
    outputs = [
        desc.File(name="report", label="Report", description="", value="{nodeCacheFolder}/report.txt"),
        desc.File(name="output", label="SfMData", description="", value="{nodeCacheFolder}/sfm.abc"),
        desc.File(name="cameras", label="Cameras", description="", value="{nodeCacheFolder}/cameras.sfm"),
    ]


@pytest.fixture
def fakeBindings(tmp_path, monkeypatch):
    package = tmp_path / "bindings" / "pyalicevision"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "sfmData.py").write_text(FAKE_SFMDATA)
    (package / "sfmDataIO.py").write_text(FAKE_SFMDATAIO)
    # The script runs with Meshroom's environment: nodes without plugin environment
    monkeypatch.setenv("PYTHONPATH", str(package.parent))


@pytest.fixture
def call(tmp_path):
    with registeredNodeTypes([SfmWriter]):
        graph = Graph("")
        graph.cacheDir = str(tmp_path / "cache")
        node = graph.addNewNode("SfmWriter")
        withoutSfm = graph.addNewNode("SfmWriter")
        for name in ("output", "cameras"):
            withoutSfm.attribute(name).value = "/no/sfm/here.txt"
        tools = {t.name: t for t in execution.createExecutionTools(Session(lambda: graph, lambda: []))}

        def callTool(**arguments):
            result = tools["meshroom_get_sfm_stats"].handler(arguments)
            return json.loads(result["content"][0]["text"]), result["isError"]
        callTool.node = node
        yield callTool


def writeOutput(node, name, content) -> str:
    path = node.attribute(name).evalValue
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(content, f)
    return path


def test_sfmStats(call, fakeBindings):
    data, isError = call(node="SfmWriter_1")
    assert isError and data["error"] == "NO_FILE"
    path = writeOutput(call.node, "output", CONTENT)
    data, isError = call(node="SfmWriter_1")
    assert not isError, data
    assert data["attribute"] == "output" and data["file"] == path  # The first SfMData output
    assert (data["viewCount"], data["reconstructedViews"], data["poses"], data["landmarks"], data["observations"]) == \
        (3, 2, 2, 4, 7)
    assert data["trackLength"] == {"min": 1, "median": 2.0, "mean": 1.75, "max": 2}
    assert data["observationsPerReconstructedView"] == {"min": 3, "median": 3.5, "mean": 3.5, "max": 4}
    assert data["intrinsics"] == [{"intrinsicId": 7, "type": "pinhole", "views": 3, "reconstructedViews": 2}]
    # Not reconstructed first, then the least observed
    assert [(v["image"], v["observations"]) for v in data["views"]] == [("b.jpg", 0), ("c.jpg", 3), ("a.jpg", 4)]

    writeOutput(call.node, "cameras", {**CONTENT, "landmarks": []})
    data, isError = call(node="SfmWriter_1", attribute="cameras")
    assert not isError and data["landmarks"] == 0 and data["trackLength"] is None, data


def test_sfmStatsRefusals(call, fakeBindings, monkeypatch):
    for arguments, code in [({"node": "SfmWriter_2"}, "NO_SFM_OUTPUT"), ({"node": "SfmWriter_1", "attribute": "nope"},
                            "INVALID_ARGUMENT"), ({"node": "Nope_1"}, "NODE_NOT_FOUND")]:
        data, isError = call(**arguments)
        assert isError and data["error"] == code, (arguments, data)
    call.node.attribute("output").value = "{nodeCacheFolder}/broken.abc"
    writeOutput(call.node, "output", CONTENT)
    data, isError = call(node="SfmWriter_1")
    assert isError and data["error"] == "READ_FAILED" and "could not read" in data["message"], data
    call.node.attribute("output").value = "{nodeCacheFolder}/slow.abc"
    writeOutput(call.node, "output", CONTENT)
    monkeypatch.setattr(execution, "SFM_STATS_TIMEOUT", 1)
    data, isError = call(node="SfmWriter_1")
    assert isError and data["error"] == "TIMEOUT", data


def test_sfmStatsWithoutBindings(call, tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "empty"))
    writeOutput(call.node, "output", CONTENT)
    data, isError = call(node="SfmWriter_1")
    assert isError and data["error"] == "UNAVAILABLE" and "pyalicevision" in data["message"], data
