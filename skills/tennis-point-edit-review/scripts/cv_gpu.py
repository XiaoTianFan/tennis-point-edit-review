"""Opt-in local CUDA pilot for ball and optional pose observations.

No arguments: recommend native review without probing hardware, importing a
model, reading a video or acquiring weights. The pilot checkpoints real work.
"""
import argparse
import json
import math
from pathlib import Path
import time


def native(reason, **extra):
    return dict(route="native", reason=reason, **extra)


def requested(config):
    players = config.get("players") or {}
    return any(section.get("device") == "cuda" for section in
               (config, players, players.get("appearance", {})))


def device():
    import torch
    if not torch.cuda.is_available() or not torch.version.cuda:
        raise ValueError("No available local CUDA device")
    index = torch.cuda.current_device()
    p = torch.cuda.get_device_properties(index)
    free, total = torch.cuda.mem_get_info(index)
    info = dict(name=p.name, index=index, capability=[p.major, p.minor],
                multiprocessors=p.multi_processor_count, totalBytes=total,
                cuda=torch.version.cuda, torch=str(torch.__version__))
    if not (p.name and p.major and p.multi_processor_count and 0 < free <= total):
        raise ValueError("Incomplete local GPU specifications")
    return info, free


def _positive(n):
    return type(n) in (int, float) and math.isfinite(n) and n > 0


def decision(pilot, spec, free, seconds, reviewed):
    """Compare the same reviewed work including all cold-start and human costs."""
    if spec != pilot["device"]:
        return native("The machine, GPU or runtime changed")
    if not reviewed:
        return native("Review both tracks, visibility, event timing and false positives first")
    if not all(_positive(n) for n in (seconds, pilot["nativeSeconds"], pilot["wallSeconds"],
                                      pilot["peakReservedBytes"], free)):
        return native("Supply measured costs and complete hardware information")
    if free < 1.2 * pilot["peakReservedBytes"]:
        return native("Insufficient free memory for the observed workload")
    if not pilot["ballFrames"] or (pilot.get("tracksPlayers", True) and not pilot["playerFrames"]):
        return native("Missing visible ball or player observations")
    ratio = pilot["nativeSeconds"] / (pilot["wallSeconds"] + seconds)
    if ratio < 1.2:
        return native("Less than a 20% throughput advantage after review", measuredRatio=ratio)
    return dict(route="cuda", measuredRatio=ratio)


def pilot(source, directory, config, seconds):
    started = time.perf_counter()
    if not _positive(seconds):
        return native("Time an equivalent native review of the same first chunk first")
    if not requested(config):
        return native("Explicit local CUDA configuration required")
    chunk = config.get("chunkFrames")
    if type(chunk) is not int or not 24 <= chunk <= 600:
        return native("Choose an explicit representative pilot chunk of 24–600 frames")
    spec, free = device()
    import torch
    from cv_stream import scan, read, save
    torch.cuda.reset_peak_memory_stats()
    result = scan(source, directory, config, stop_after_chunks=1)
    torch.cuda.synchronize()
    if result["status"] != "checkpointed" or result["frames"] != chunk:
        return native("Source too short for a comparable pilot")
    state = read(directory/"state.json")
    path = directory/"chunks"/state["chunks"][0]["file"]
    ball, players = 0, 0
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            ball += bool(row["modelCandidates"])
            if "players" in config:
                players += bool(row["playerObservations"]["detections"])
    report = dict(device=spec, freeBytes=free, peakReservedBytes=torch.cuda.max_memory_reserved(),
                  nativeSeconds=seconds, wallSeconds=time.perf_counter()-started,
                  frames=chunk, ballFrames=ball, tracksPlayers="players" in config,
                  playerFrames=players, runId=result["runId"])
    save(directory/"pilot.json", report)
    return native("Pilot only. Inspect the local checkpoint before explicitly continuing", pilot=report)


def resume(source, directory, config, seconds, reviewed, stop_after_chunks=None):
    from cv_stream import read, scan
    report = read(directory/"pilot.json")
    if report["runId"] != read(directory/"state.json")["runId"]:
        return native("Pilot does not belong to this run")
    verdict = decision(report, *device(), seconds, reviewed)
    if verdict["route"] == "cuda":
        # scan verifies the source, every committed chunk, model, code and
        # configuration before loading a backend. Reuse the whole first chunk.
        result = scan(source, directory, config, resume=True, stop_after_chunks=stop_after_chunks)
        verdict.update(status=result["status"], runId=result["runId"])
    return verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--probe", action="store_true", help="Inspect local CUDA name, memory and capability only")
    action.add_argument("--pilot", action="store_true", help="Run one bounded, resumable chunk")
    action.add_argument("--continue-gpu", action="store_true", help="Continue only after a winning reviewed pilot")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--stop-after-chunks", type=int, help="Optional limit when continuing a reviewed pilot")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--native-seconds", type=float, help="Measured native time to the same usable observations")
    parser.add_argument("--review-seconds", type=float, help="Extra time spent inspecting/fixing pilot output")
    parser.add_argument("--quality-checked", action="store_true", help="The pilot matches native review quality")
    args = parser.parse_args()
    try:
        if args.probe:
            spec, free = device()
            report = native("Specifications alone cannot predict a speedup", device=spec, freeBytes=free)
        elif args.pilot or args.continue_gpu:
            if not all((args.source, args.directory, args.config)):
                parser.error("Specify local --source, --directory and --config")
            from job_workspace import safe_path
            params = (safe_path(args.source), safe_path(args.directory),
                      json.loads(safe_path(args.config).read_text(encoding="utf-8")))
            if args.pilot:
                report = pilot(*params, args.native_seconds)
            else:
                report = resume(*params, args.review_seconds, args.quality_checked, args.stop_after_chunks)
        else:
            report = native("Use local agent review by default")
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
        report = native("Local pilot unavailable. Keep the checkpoint separate", detail=str(exc))
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
