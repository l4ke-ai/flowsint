import asyncio
from typing import Any, Dict, List, Optional, Union

from flowsint_enrichers import ENRICHER_REGISTRY

from ..utils import to_json_serializable
from .enricher_base import Enricher
from .logger import Logger
from .run import Run
from .types import FlowBranch
from .vault import VaultProtocol


class StepFailed(Exception):
    """The step gave only errors; its enricher has already logged them."""


class FlowOrchestrator(Run):
    """
    Orchestrator for running a list of enrichers.
    """

    def __init__(
        self,
        sketch_id: Optional[str],
        scan_id: str,
        enricher_branches: List[FlowBranch],
        vault: Optional[VaultProtocol] = None,
    ):
        super().__init__(sketch_id, scan_id)
        self.vault = vault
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

            enricher_name = node.enricher_name
            if not enricher_name:
                raise ValueError(f"Step '{node_id}' has no enricher")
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

    def scan(self, values: List[Any]) -> Dict[str, Any]:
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
