"""
Statistics of an SfMData file (the cameras and 3D points of a structure from motion), printed as JSON on the last
line of stdout: python sfmStats.py <file>

Run by meshroom_get_sfm_stats in its own process, in the environment of the node's plugin: it needs pyalicevision,
and a long load or a crash of the bindings must not reach Meshroom. It imports nothing from Meshroom.
"""
import json
import statistics
import sys
import time

NO_PYALICEVISION = 3  # Exit code when pyalicevision cannot be imported


def summary(values: list):
    """ Minimum, median, mean and maximum of a list of numbers, None for an empty list. """
    if not values:
        return None
    return {"min": min(values), "median": statistics.median(values), "mean": round(statistics.fmean(values), 3),
            "max": max(values)}


def sfmStats(path: str) -> dict:
    """ Views (reconstructed or not, with their number of observations), intrinsics, landmarks and track lengths. """
    from pyalicevision import sfmData, sfmDataIO
    start = time.time()
    data = sfmData.SfMData()
    if not sfmDataIO.load(data, path, sfmDataIO.ALL):
        raise RuntimeError(f"AliceVision could not read {path}")
    loadSeconds = time.time() - start

    observations = {}
    trackLengths = []
    for _, landmark in data.getLandmarks().items():
        viewIds = list(landmark.getMapObservations().keys())
        trackLengths.append(len(viewIds))
        for viewId in viewIds:
            observations[viewId] = observations.get(viewId, 0) + 1

    views = []
    viewsPerIntrinsic = {}
    for viewId, view in data.getViews().items():
        reconstructed = bool(data.isPoseAndIntrinsicDefined(view))
        viewsPerIntrinsic.setdefault(view.getIntrinsicId(), []).append(reconstructed)
        views.append({"viewId": viewId, "image": view.getImageInfo().getImagePath(), "reconstructed": reconstructed,
                      "observations": observations.get(viewId, 0)})
    # The views to look at first: the ones not reconstructed, then the least observed
    views.sort(key=lambda v: (v["reconstructed"], v["observations"], v["viewId"]))
    reconstructedViews = [v for v in views if v["reconstructed"]]
    intrinsics = [{"intrinsicId": intrinsicId, "type": intrinsic.getTypeStr(),
                   "views": len(viewsPerIntrinsic.get(intrinsicId, [])),
                   "reconstructedViews": sum(viewsPerIntrinsic.get(intrinsicId, []))}
                  for intrinsicId, intrinsic in data.getIntrinsics().items()]
    return {
        "viewCount": len(views),
        "reconstructedViews": len(reconstructedViews),
        "poses": len(data.getPoses()),
        "rigs": len(data.getRigs()),
        "landmarks": len(trackLengths),
        "observations": sum(trackLengths),
        "trackLength": summary(trackLengths),
        "observationsPerReconstructedView": summary([v["observations"] for v in reconstructedViews]),
        "intrinsics": intrinsics,
        "views": views,
        "loadSeconds": round(loadSeconds, 3),
    }


if __name__ == "__main__":
    try:
        result = sfmStats(sys.argv[1])
    except ImportError as e:
        print(f"pyalicevision cannot be imported: {e}", file=sys.stderr)
        sys.exit(NO_PYALICEVISION)
    print(json.dumps(result))
