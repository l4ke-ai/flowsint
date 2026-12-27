import asyncio
from typing import Any, Dict, List, Optional, Union

from flowsint_enrichers import ENRICHER_REGISTRY

from ..utils import to_json_serializable
from .enricher_base import Enricher
from .logger import Logger
from .types import FlowBranch, FlowStep
from .vault import VaultProtocol


class StepFailed(Exception):
    """The step gave only errors; its enricher has already logged them."""


class FlowOrchestrator(Enricher):
    """
    Orchestrator for running a list of enrichers.
    """

    # The enrichers of the flow separate the inputs themselves.
    takes_all_inputs = True

    def __init__(
        self,
        sketch_id: Optional[str],
        scan_id: str,
        enricher_branches: List[FlowBranch],
        vault: Optional[VaultProtocol] = None,
    ):
        super().__init__(sketch_id, scan_id, vault=vault)
        self.enricher_branches = enricher_branches
        self.enrichers: Dict[str, Enricher] = {}  # Map of nodeId -> enricher instance
        self._load_enrichers()

    def _load_enrichers(self) -> None:
        if not self.enricher_branches:
            raise ValueError("No enricher branches provided")

        # Collect all enricher nodes across all branches
        enricher_nodes = []
        for branch in self.enricher_branches:
            for step in branch.steps:
                if step.type == "type":
                    continue
                enricher_nodes.append(step)

        if not enricher_nodes:
            raise ValueError("No enricher nodes found in enricher branches")

        # Create enricher instances for each node
        for node in enricher_nodes:
            node_id = node.nodeId

            # Extract enricher name from nodeId (assuming format like "enricher_name-1234567890")
            enricher_name = node_id.split("-")[0]

            if not ENRICHER_REGISTRY.enricher_exists(enricher_name):
                raise ValueError(f"Enricher '{enricher_name}' not found in registry")

            # Pass the step params to the enricher instance
            enricher_params = (
                node.params if hasattr(node, "params") and node.params else {}
            )
            enricher = ENRICHER_REGISTRY.get_enricher(
                enricher_name,
                self.sketch_id,
                self.scan_id,
                vault=self.vault,
                params=enricher_params,
            )
            self.enrichers[node_id] = enricher

    def resolve_reference(self, ref_value: str, results_mapping: Dict[str, Any]) -> Any:
        """
        Resolve a reference value from the results mapping.
        References could be just the key name like "transformed_domain".
        """
        if ref_value in results_mapping:
            return results_mapping[ref_value]
        return None

    # No callers anywhere in the codebase — dead code. Its two return
    # statements disagree (a dict in the no-inputs-resolved branch, a single
    # resolved value via the last loop-iteration's input_key otherwise),
    # which List[Any] never matched; typed Any here rather than guessing at
    # the intended behavior of code nothing exercises.
    def prepare_enricher_inputs(
        self, step: FlowStep, results_mapping: Dict[str, Any], initial_values: List[str]
    ) -> Any:
        """
        Prepare the inputs for an enricher based on the references and previous results.
        Handles single references, lists, and direct values.
        """
        inputs = {}

        for input_key, input_ref in step.inputs.items():
            # Cas 1 : une seule référence (string)
            if isinstance(input_ref, str):
                resolved = self.resolve_reference(input_ref, results_mapping)
                if resolved is not None:
                    inputs[input_key] = resolved

            # Cas 2 : liste de références ou valeurs
            elif isinstance(input_ref, list):
                resolved_items = []
                for item in input_ref:
                    if isinstance(item, str) and item in results_mapping:
                        resolved_items.append(results_mapping[item])
                    else:
                        resolved_items.append(item)  # valeur directe
                inputs[input_key] = resolved_items

            else:
                # Cas inattendu (valeur directe ?)
                inputs[input_key] = input_ref

        # Si aucun input n'a été résolu, utiliser les valeurs initiales
        if not inputs:
            enricher = self.enrichers.get(step.nodeId)
            if enricher:
                primary_key = enricher.key()
                return {primary_key: initial_values}
        else:
            enricher = self.enrichers.get(step.nodeId)
        return inputs[input_key]

    def update_results_mapping(
        self,
        # Callers only ever pass enricher.execute()'s result through, which
        # is validated as dict-or-list upstream — the body below only makes
        # sense for the dict case (list membership/indexing by a string key
        # would raise), a pre-existing gap not fixed here since it changes
        # runtime behavior for enrichers whose outputs are list-shaped.
        outputs: Union[Dict[str, Any], List[Any]],
        step_outputs: Dict[str, str],
        results_mapping: Dict[str, Any],
    ) -> None:
        """
        Update the results mapping with new outputs from an enricher.
        """
        for output_key, output_ref in step_outputs.items():
            if output_key in outputs:
                results_mapping[output_ref] = outputs[output_key]  # type: ignore[index,call-overload]

    @classmethod
    def name(cls) -> str:
        return "enricher_orchestrator"

    @classmethod
    def category(cls) -> str:
        return "composite"

    @classmethod
    def key(cls) -> str:
        return "values"

    @classmethod
    def input_schema(cls) -> Dict[str, str]:
        return {"values": "array<string>"}

    @classmethod
    def output_schema(cls) -> Dict[str, str]:
        return {"branches": "array", "results": "dict"}

    # Deliberately not Liskov-compatible with Enricher.scan (async, returns
    # List[Dict[str, Any]]): the orchestrator returns one aggregate result
    # for the whole flow run, not a per-item list, and this sync entry point
    # exists for callers outside the async enricher-execution path. Not
    # changing the signature here — that's a behavioral call about how
    # FlowOrchestrator is actually invoked, not a typing fix.
    def scan(self, values: List[Any]) -> Dict[str, Any]:  # type: ignore[override]
        """
        Synchronous implementation of scan that runs the async version in an event loop
        """
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            results = loop.run_until_complete(self._async_scan(values))
            return results
        finally:
            loop.close()

    def count_results(self, results: Any) -> int:
        """What all steps have found. The branches may share a step, it counts once."""
        found = {
            step["nodeId"]: len(step["outputs"])
            for branch in results["branches"]
            for step in branch["steps"]
            if step["status"] == "completed"
        }
        return sum(found.values())

    async def _async_scan(self, values: List[Any]) -> Dict[str, Any]:
        """
        The actual async implementation of the scan logic
        """
        self.errors = []
        self.found = False

        results: Dict[str, Any] = {
            "initial_values": values,
            "branches": [],
            "results": {},
        }
        Logger.pending(self.sketch_id, {"message": "Starting enricher..."})

        # Global mapping of output references to actual values
        results_mapping: Dict[str, Any] = {}
        # Cache for enricher results to avoid recomputation
        enricher_results_cache: Dict[str, Any] = {}

        sum(len(branch.steps) for branch in self.enricher_branches)
        completed_steps = 0

        # Process each branch
        for branch in self.enricher_branches:
            branch_id = branch.id
            branch_name = branch.name
            branch_results: Dict[str, Any] = {
                "id": branch_id,
                "name": branch_name,
                "steps": [],
            }

            # Process each step in the branch
            enricher_inputs = values
            for step in branch.steps:
                if step.type == "type":
                    continue

                node_id = step.nodeId
                enricher = self.enrichers.get(node_id)

                if not enricher:
                    Logger.error(
                        self.sketch_id,
                        {"message": f"Enricher not found for node {node_id}"},
                    )
                    continue

                enricher_name = enricher.name()

                step_result: Dict[str, Any] = {
                    "nodeId": node_id,
                    "enricher": enricher_name,
                    "status": "error",  # Default to error, will update on success
                }

                try:
                    # Update status for current step
                    completed_steps += 1
                    if not enricher_inputs:
                        error_msg = "No inputs available"
                        # Without this the chain stops silently and the flow still reports success.
                        Logger.warn(
                            self.sketch_id,
                            {
                                "message": f"Enricher {enricher_name} skipped: previous step returned no results."
                            },
                        )
                        step_result["error"] = error_msg
                        branch_results["steps"].append(step_result)
                        continue

                    # Check if we already have results for this enricher with these inputs
                    cache_key = f"{node_id}:{str(enricher_inputs)}"
                    if cache_key in enricher_results_cache:
                        outputs = enricher_results_cache[cache_key]
                    else:
                        # Execute the enricher
                        outputs = await enricher.execute(enricher_inputs)
                        if not isinstance(outputs, (dict, list)):
                            raise ValueError(
                                f"Enricher '{enricher_name}' returned unsupported output format"
                            )
                        self.errors += [
                            f"{enricher_name}: {e}" for e in enricher.errors
                        ]
                        self.found = self.found or bool(outputs)
                        if enricher.errors and not outputs:
                            raise StepFailed("\n".join(enricher.errors))
                        # Cache the results
                        enricher_results_cache[cache_key] = outputs

                    # Store the outputs in the step result (serialize to avoid JSON issues)
                    step_result["outputs"] = to_json_serializable(outputs)
                    step_result["status"] = "completed"

                    # Update the global results mapping with the outputs
                    self.update_results_mapping(outputs, step.outputs, results_mapping)
                    # Also store the raw outputs in the main results
                    results["results"][node_id] = outputs
                    enricher_inputs = outputs

                except Exception as e:
                    error_msg = str(e)
                    if not isinstance(e, StepFailed):
                        error_msg = f"Error during scan: {e}"
                        Logger.error(self.sketch_id, {"message": error_msg})
                        self.errors.append(f"{enricher_name}: {e}")
                    step_result["error"] = error_msg
                    results["results"][node_id] = {"error": error_msg}

                branch_results["steps"].append(step_result)

                # A failed step stops its own branch, the others go on
                if step_result["status"] == "error":
                    break

            results["branches"].append(branch_results)

        # Include the final reference mapping for debugging
        results["reference_mapping"] = results_mapping

        self.log_outcome("Flow")
        return results
