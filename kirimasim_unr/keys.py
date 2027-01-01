"""The point, model and run keys of spec IN-04.

Each key is the SHA-256 of a canonical JSON structure that names its own
layout version. Change ``KEY_VERSION`` whenever a key's parts change, so that
verdicts under old keys are never reused.
"""

from __future__ import annotations

from typing import Any

from .jsonutil import digest
from .plan import BinRef, Plan, Target

KEY_VERSION = "kirimasim-unr.keys/1"


def point_key(design: str, kind: str, name: str, source: tuple[int, int, int],
              ordinal: int | None = None, arm: str | None = None, bin_ref: BinRef | None = None) -> str:
    """The simulation design, kind, full hierarchy and source of a point.

    A code point (U3) adds its ordinal and arm; the key of a cover is as before.
    """
    content: dict[str, Any] = {
        "key": "point",
        "version": KEY_VERSION,
        "design": design,
        "kind": kind,
        "name": name,
        "source": list(source),
    }
    if ordinal is not None:
        content.update(ordinal=ordinal, arm=arm)
    if bin_ref is not None:
        content["bin"] = bin_ref.record()
    return digest(content)


def model_key(plan: Plan, target: Target, dut_sha256: list[str], *, bin_hits_per_match: int = 1) -> str:
    """The DUT sources and the formal model conditions, without search limits.

    U0 does no semantic analysis, so the model is the DUT source contents in
    order, the formal top, clock, edge, initial values, inputs and
    assumptions, and the target's kind and label. depth, timeout_s and
    backends belong to the run key only.
    """
    hint = {}
    if plan.bin_search and (target.id in plan.bin_search.conditions or target.id in plan.bin_search.crosses):
        # U5. Bind a mapped bin to its resolved simultaneous conditions.
        # A replay width or another search depth does not change them.
        hint = {"before_posedge": plan.bin_search.terms(target.id)}
        if bin_hits_per_match > 1:
            hint["hits_per_match"] = bin_hits_per_match
    return digest({
        "key": "model",
        **plan.source_layout,
        "version": KEY_VERSION,
        "dut_sources": dut_sha256,
        "top": plan.formal_top,
        "clock": plan.clock,
        "edge": plan.edge,
        "initial": plan.initial,
        "inputs": [{"name": i.name, "width": i.width} for i in plan.inputs],
        "assumptions": list(plan.assumptions),
        "target": ({"kind": target.kind, "name": target.name, "bin": target.bin_ref.record(),
                    "source": list(target.source[1:]), **hint} if target.bin_ref is not None else
                   {"kind": target.kind, "label": target.label} if target.ordinal is None else
                   {"kind": target.kind, "name": target.name, "source": list(target.source[1:]),
                    "ordinal": target.ordinal, "arm": target.arm}),
    })


def run_key(
    point: str,
    model: str,
    command: str,
    inputs: list[dict[str, str]],
    plan_sha256: str,
    tools: dict[str, Any],
    plan: Plan,
) -> str:
    """The point and model keys, input hashes, plan, tools and search limits.

    Dates and output paths are not part of it.
    """
    return digest({
        "key": "run",
        "version": KEY_VERSION,
        "point_key": point,
        "model_key": model,
        "command": command,
        "inputs": inputs,
        "plan": plan_sha256,
        "tools": tools,
        "search": {
            "depth": plan.depth,
            "timeout_s": plan.timeout_s,
            "backends": list(plan.backends),
        },
    })


def search_key(plan: Plan, dut_sha256: list[str], backend: str, tools: dict[str, Any]) -> str:
    """One verifier run over the whole DUT: every cover of the same model at once.

    The model parts of ``model_key`` without the target, the backend and its
    executables, and the search limits. The evidence of the run is kept
    under ``evidence/<search_key>/``.
    """
    return digest({
        "key": "search",
        **plan.source_layout,
        "version": KEY_VERSION,
        "dut_sources": dut_sha256,
        "top": plan.formal_top,
        "clock": plan.clock,
        "edge": plan.edge,
        "initial": plan.initial,
        "inputs": [{"name": i.name, "width": i.width} for i in plan.inputs],
        "assumptions": list(plan.assumptions),
        "backend": backend,
        "tools": tools,
        "search": {"depth": plan.depth, "timeout_s": plan.timeout_s,
                   **({"native_budget": plan.native_budget.record()}
                      if backend == "native" and plan.native_budget else {}),
                   **({"native_antecedents": True}
                      if backend == "native" and plan.native_budget and plan.native_budget.antecedents else {})},
    })


def proof_key(plan: Plan, dut_sha256: list[str], tools: dict[str, Any], disabled: tuple[str, ...]) -> str:
    """One run of the upstream shell for proofs (U2b): every cover of the DUT at once.

    The model parts of ``search_key``, the assumptions switched off for the
    run without the environment assumptions, the shell and checker
    executables, and the proof's time limit.
    """
    assert plan.proof is not None
    return digest({
        "key": "proof",
        "version": KEY_VERSION,
        "dut_sources": dut_sha256,
        "top": plan.formal_top,
        "clock": plan.clock,
        "edge": plan.edge,
        "initial": plan.initial,
        "inputs": [{"name": i.name, "width": i.width} for i in plan.inputs],
        "assumptions": list(plan.assumptions),
        "disabled": list(disabled),
        "routes": list(plan.proof.routes),
        "tools": tools,
        "timeout_s": plan.proof.timeout_s,
    })
