import asyncio
from abc import ABC, abstractmethod
from hashlib import sha256
from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, create_model
from pydantic.config import ConfigDict

from flowsint_types import FlowsintType

from ..utils import resolve_type
from .enums import EventLevel
from .graph import GraphService, create_graph_service
from .graph.serializer import GraphSerializer
from .logger import Logger, collect_errors
from .redaction import remember_secret
from .url_safety import validate_url_safe
from .vault import VaultProtocol


class InvalidEnricherParams(Exception):
    pass


def build_params_model(params_schema: list) -> Type[BaseModel]:
    """
    Build a strict Pydantic model from a params_schema.
    Unknown fields will raise a validation error.

    Note: Vault secrets are always optional in the Pydantic model to allow
    for deferred configuration. Required validation happens after vault resolution.
    """
    fields: Dict[str, Any] = {}

    for param in params_schema:
        name = param["name"]
        type = str  # You can later enhance this to support int, bool, etc.
        required = param.get("required", False)
        param_type = param.get("type", "string")

        # Vault secrets are always optional in Pydantic validation
        # Required validation happens after vault resolution
        if param_type == "vaultSecret":
            default = param.get("default", None)
        else:
            default = ... if required else param.get("default")

        fields[name] = (
            Optional[type],
            Field(default=default, description=param.get("description", "")),
        )

    model: Type[BaseModel] = create_model(
        "ParamsModel", __config__=ConfigDict(extra="forbid"), **fields
    )

    return model


class Enricher(ABC):
    """
    Abstract base class for all enrichers.

    ## InputType and OutputType Pattern

    Enrichers only need to define InputType and OutputType as class attributes.
    The base class automatically handles schema generation:

    ```python
    from typing import List
    from flowsint_types import Domain
    from flowsint_types import Ip

    class MyEnricher(Enricher):
        # Define types as class attributes (base types, not lists)
        InputType = Domain
        OutputType = Ip

        @classmethod
        def name(cls):
            return "my_enricher"

        @classmethod
        def category(cls):
            return "Domain"

        @classmethod
        def key(cls):
            return "domain"

        # preprocess receives a list and returns a list of validated InputType instances
        def preprocess(self, data: List) -> List[InputType]:
            # Generic implementation handles validation automatically
            return super().preprocess(data)

        # scan receives a list of InputType and returns a list of OutputType
        async def scan(self, data: List[InputType]) -> List[OutputType]:
            results: List[OutputType] = []
            # ... implementation
            return results

    # Make types available at module level for easy access
    InputType = MyEnricher.InputType
    OutputType = MyEnricher.OutputType
    ```

    The base class automatically provides:
    - Generic preprocess() that validates inputs using InputType
    - input_schema() method using InputType
    - output_schema() method using OutputType
    - Error handling for missing type definitions
    - Consistent schema generation across all enrichers

    Subclasses can override input_schema() or output_schema() if needed for special cases.
    """

    # Abstract type aliases that must be defined in subclasses for runtime use
    InputType = NotImplemented
    OutputType = NotImplemented

    # Inputs are processed one at a time, so that a result cannot be linked to
    # an input it was not found by. Set to True if scan() needs all of them at
    # once, for example to send them in one request.
    takes_all_inputs: bool = False

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        params_schema: Optional[List[Dict[str, Any]]] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
        graph_service: Optional[GraphService] = None,
    ):
        self.scan_id = scan_id or "default"
        self.sketch_id = sketch_id or "system"
        self.vault = vault
        self.params_schema = params_schema or []
        self.ParamsModel = build_params_model(self.params_schema)
        self.params: Dict[str, Any] = params or {}
        # Errors of the last run, and whether it has found anything
        self.errors: List[str] = []
        self.found = False
        self._inputs: List[FlowsintType] = []

        # Initialize graph service (uses singleton connection by default)
        if graph_service:
            self._graph_service = graph_service
        else:
            self._graph_service = create_graph_service(
                sketch_id=self.sketch_id,
                enable_batching=True,
            )

        # Params is filled synchronously by the constructor. This params is generally constructed of
        # vaultSecret references, not the key directly. The idea is that the real key values are resolved after calling
        # async_init(), right before the execution.

    async def async_init(self) -> None:
        self.ParamsModel = build_params_model(self.params_schema)

        # Always resolve parameters, even if self.params is empty
        # This allows vault secrets to be fetched by name from params_schema
        resolved_params = self.resolve_params()

        # Strict validation after resolution
        try:
            validated = self.ParamsModel(**resolved_params)
            self.params = validated.model_dump()
        except ValidationError as e:
            raise InvalidEnricherParams(
                f"Enricher '{self.name()}' received invalid parameters: {e}"
            )

        for param in self.params_schema:
            value = self.params.get(param["name"])
            if param.get("type") == "url" and value:
                await asyncio.to_thread(validate_url_safe, value)

    def resolve_params(self) -> Dict[str, Any]:
        resolved = {}

        for param in self.params_schema:
            param_name = param["name"]
            param_type = param.get("type", "string")

            if param_type == "vaultSecret":
                # For vault secrets, try to get from vault by name or ID
                secret = None
                if self.vault is not None:
                    # First, check if user provided a specific vault ID in params
                    if param_name in self.params and self.params[param_name]:
                        secret = self.vault.get_secret(self.params[param_name])
                    # Otherwise, try to get the secret by the param name itself
                    if secret is None:
                        secret = self.vault.get_secret(param_name)

                    if secret is not None:
                        remember_secret(secret)
                        resolved[param_name] = secret
                    elif param.get("required", False):
                        raise Exception(
                            f"Required vault secret '{param_name}' is missing. Please go to the Vault settings and create a '{param_name}' key."
                        )

                # If no vault or no secret found, use default if available
                if param_name not in resolved and param.get("default") is not None:
                    resolved[param_name] = param["default"]
            else:
                # For non-vault params, use the provided value or default
                if param_name in self.params and self.params[param_name]:
                    resolved[param_name] = self.params[param_name]
                elif param.get("default") is not None:
                    resolved[param_name] = param["default"]

        return resolved

    @classmethod
    def required_params(self) -> bool:
        return False

    @classmethod
    @abstractmethod
    def name(cls) -> str:
        pass

    @classmethod
    def icon(cls) -> str | None:
        return None

    @classmethod
    @abstractmethod
    def category(cls) -> str:
        pass

    @classmethod
    @abstractmethod
    def key(cls) -> str:
        """Primary key on which the enricher operates (e.g. domain, IP, etc.)"""

    @classmethod
    def documentation(cls) -> str:
        """
        Return formatted markdown documentation for this enricher.
        Override this method to provide custom documentation.
        Falls back to cleaned docstring if not overridden.
        """
        import inspect

        return inspect.cleandoc(cls.__doc__ or "No documentation available.")

    @classmethod
    def input_schema(cls) -> Dict[str, Any]:
        """
        Generate input schema from InputType class attribute.
        Subclasses don't need to override this unless they have special requirements.
        """
        return cls.generate_input_schema()

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        """Can be overridden in subclasses to declare required parameters"""
        return []

    @classmethod
    def output_schema(cls) -> Dict[str, Any]:
        """
        Generate output schema from OutputType class attribute.
        Subclasses don't need to override this unless they have special requirements.
        """
        return cls.generate_output_schema()

    @classmethod
    def generate_input_schema(cls) -> Dict[str, Any]:
        """
        Helper method to generate input schema from InputType class attribute.

        Raises:
            NotImplementedError: If InputType is not defined in the subclass
        """
        if cls.InputType is NotImplemented:
            raise NotImplementedError(f"InputType must be defined in {cls.__name__}")

        adapter = TypeAdapter(cls.InputType)
        schema = adapter.json_schema()

        # Handle different schema structures
        # Check for direct properties first (even if $defs exists for nested types)
        if "properties" in schema and "title" in schema:
            # Direct type definition (e.g., Domain, Ip, Website)
            return {
                "type": schema.get("title", "Any"),
                "properties": [
                    {"name": prop, "type": resolve_type(info, schema)}
                    for prop, info in schema["properties"].items()
                ],
            }
        elif "$defs" in schema and schema["$defs"] and "$ref" in schema:
            # Reference to a type in $defs
            type_name = schema["$ref"].split("/")[-1]
            details = schema["$defs"][type_name]
            return {
                "type": type_name,
                "properties": [
                    {"name": prop, "type": resolve_type(info, schema)}
                    for prop, info in details["properties"].items()
                ],
            }
        else:
            # Fallback for unknown schema structures
            return {
                "type": schema.get("title", "Any"),
                "properties": [{"name": "value", "type": "object"}],
            }

    @classmethod
    def generate_output_schema(cls) -> Dict[str, Any]:
        """
        Helper method to generate output schema from OutputType class attribute.

        Raises:
            NotImplementedError: If OutputType is not defined in the subclass
        """
        if cls.OutputType is NotImplemented:
            raise NotImplementedError(f"OutputType must be defined in {cls.__name__}")

        adapter = TypeAdapter(cls.OutputType)
        schema = adapter.json_schema()

        # Handle different schema structures
        # Check for direct properties first (even if $defs exists for nested types)
        if "properties" in schema and "title" in schema:
            # Direct type definition (e.g., Domain, Ip, Website)
            return {
                "type": schema.get("title", "Any"),
                "properties": [
                    {"name": prop, "type": resolve_type(info, schema)}
                    for prop, info in schema["properties"].items()
                ],
            }
        elif "$defs" in schema and schema["$defs"] and "$ref" in schema:
            # Reference to a type in $defs
            type_name = schema["$ref"].split("/")[-1]
            details = schema["$defs"][type_name]
            return {
                "type": type_name,
                "properties": [
                    {"name": prop, "type": resolve_type(info, schema)}
                    for prop, info in details["properties"].items()
                ],
            }
        else:
            # Fallback for unknown schema structures
            return {
                "type": schema.get("title", "Any"),
                "properties": [{"name": "value", "type": "object"}],
            }

    @abstractmethod
    async def scan(self, values: List[str]) -> List[Dict[str, Any]]:
        pass

    def get_params(self) -> Dict[str, Any]:
        return self.params

    def get_secret(self, key_name: str, default: Any = None) -> Any:
        """
        Get a secret value by key name.
        The secret is automatically resolved from the vault during async_init.

        Args:
            key_name: The name of the secret parameter (e.g., "WHOXY_API_KEY")
            default: Default value if secret is not found

        Returns:
            The secret value from the vault, or default if not found
        """
        value = self.params.get(key_name, default)
        # If the value is None, return the default instead (allows fallback to env vars)
        secret = value if value is not None else default
        # The default is usually a key from the environment.
        remember_secret(secret)
        return secret

    def preprocess(self, values: List) -> List:
        """
        Generic preprocess that validates and converts input using InputType.
        Automatically handles dicts, objects, and strings (using the model's primary field).
        Invalid items are skipped, execute() tells how many.

        Note: InputType should be defined as the base type (e.g., Ip, Domain),
        not as a List (e.g., List[Ip]). The preprocess method expects a list of values
        and returns a list of validated InputType instances.
        """
        if self.InputType is NotImplemented:
            return values

        base_type = self.InputType
        adapter = TypeAdapter(base_type)

        primary_field = None
        if issubclass(base_type, BaseModel):
            for name, field in base_type.model_fields.items():
                if field.json_schema_extra and field.json_schema_extra.get("primary"):
                    primary_field = name
                    break
            if primary_field is None:
                # fallback : premier champ requis ou premier champ disponible
                for name, field in base_type.model_fields.items():
                    if field.is_required():
                        primary_field = name
                        break
                if primary_field is None:
                    primary_field = next(iter(base_type.model_fields.keys()))

        cleaned = []

        for item in values:
            try:
                if isinstance(item, str) and primary_field:
                    item = {primary_field: item}

                validated = adapter.validate_python(item)
                cleaned.append(validated)
            except Exception:
                continue

        return cleaned

    # input_data's real element type is whatever the subclass's InputType
    # is (same as results/InputType/OutputType elsewhere in this class) —
    # Any here for the same reason, not a str-typed default that happened
    # to be wrong.
    def postprocess(
        self, results: List[Dict[str, Any]], input_data: Optional[List[Any]] = None
    ) -> List[Dict[str, Any]]:
        return results

    async def process_inputs(self, inputs: List[Any]) -> List[Dict[str, Any]]:
        """Run scan() and postprocess(), separately for each input.

        A failed input does not stop the others. The error is raised only if
        every input has failed.
        """
        if self.takes_all_inputs or len(inputs) == 1:
            self._set_inputs(inputs)
            return self.postprocess(await self.scan(inputs), inputs)

        results: List[Dict[str, Any]] = []
        errors: List[Exception] = []
        for item in inputs:
            self._set_inputs([item])
            try:
                results.extend(self.postprocess(await self.scan([item]), [item]))
            except Exception as e:
                errors.append(e)
                Logger.error(
                    self.sketch_id,
                    {
                        "message": f"Enricher {self.name()} failed for {getattr(item, 'nodeLabel', item)}: {e}"
                    },
                )
        if errors and len(errors) == len(inputs):
            raise errors[-1]
        return results

    def _set_inputs(self, inputs: List[Any]) -> None:
        """Remember what is being processed, see _set_key()."""
        self._inputs = [item for item in inputs if isinstance(item, FlowsintType)]
        for item in self._inputs:
            item.nodeKey = GraphSerializer.node_key(item)

    @property
    def outcome(self) -> EventLevel:
        """COMPLETED, WARNING for a partial result, FAILED if there are only errors."""
        if not self.errors:
            return EventLevel.COMPLETED
        return EventLevel.WARNING if self.found else EventLevel.FAILED

    def count_results(self, results: Any) -> Optional[int]:
        """How many entities a run has found, None if it cannot be told."""
        return len(results) if isinstance(results, list) else None

    def log_outcome(self, title: str) -> None:
        """The last line of a run in the log."""
        text = {
            EventLevel.COMPLETED: "finished."
            if self.found
            else "finished, nothing found.",
            EventLevel.WARNING: "finished with errors, the result is partial.",
            EventLevel.FAILED: "failed.",
        }[self.outcome]
        Logger.completed(
            self.sketch_id, {"message": f"{title} {text}"}, outcome=self.outcome
        )

    async def execute(self, values: List[Any]) -> List[Dict[str, Any]]:
        """Run the enricher. Does not raise: failures are in `self.errors`."""
        with collect_errors() as self.errors:
            results = await self._execute(values)
        self.found = bool(results)
        if self.name() != "enricher_orchestrator":
            self.log_outcome(f"Enricher {self.name()}")
        return results

    async def _execute(self, values: List[Any]) -> List[Dict[str, Any]]:
        is_flow = self.name() == "enricher_orchestrator"
        if not is_flow:
            Logger.info(self.sketch_id, {"message": f"Enricher {self.name()} started."})
        try:
            try:
                await self.async_init()
                preprocessed = self.preprocess(values)
                if skipped := len(values) - len(preprocessed):
                    # Without the values: they may be personal data
                    expected = getattr(self.InputType, "__name__", self.InputType)
                    message = f"{skipped} of {len(values)} inputs do not fit the type {expected}"
                    if not preprocessed:
                        raise ValueError(message)
                    Logger.warn(self.sketch_id, {"message": f"{message}, skipped."})
                processed = await self.process_inputs(preprocessed)
            finally:
                # What was found before a failure must not be lost
                self._graph_service.flush()

            return processed

        except Exception as e:
            if not is_flow:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Enricher {self.name()} errored: {str(e)}"},
                )
            return []

    def create_node(self, node_obj: FlowsintType) -> None:
        """
        Create a single Neo4j node.

        The following properties are automatically added to every node:
        - type: Lowercase version of node_type
        - sketch_id: Current sketch ID from enricher context
        - label: Automatically computed by FlowsintType, or defaults to key_value if not provided
        - created_at: ISO 8601 UTC timestamp (only on creation, not updates)

        Use Pydantic object directly:
            ```python
            self.create_node(ip)
            ```

        Args:
            node_obj: Either a Pydantic object or node label string
            **properties: Additional node properties or overrides
        """
        self._set_key(node_obj)
        if any(
            node_obj.nodeKey == item.nodeKey for item in self._inputs_like(node_obj)
        ):
            # The user or an import may have given the input its label
            self._graph_service.create_node_from_flowsint_type(
                node_obj=node_obj, keep_label=True
            )
        else:
            self._graph_service.create_node_from_flowsint_type(node_obj=node_obj)

    def _inputs_like(self, node_obj: Any) -> List[FlowsintType]:
        """The inputs that are the same entity, for one built anew from its value."""
        if not isinstance(node_obj, FlowsintType):
            return []
        identity = node_obj.compute_key() or node_obj.nodeLabel
        return [
            item
            for item in self._inputs
            if identity
            and type(item) is type(node_obj)
            and identity == (item.compute_key() or item.nodeLabel)
        ]

    def _set_key(self, node_obj: Any) -> None:
        """Give the entity the key of the input it stands for.

        A person found by an enricher often has nothing but a name. Such a person
        is the same one only if found again from the same input.
        """
        if not isinstance(node_obj, FlowsintType) or node_obj.nodeKey:
            return
        same = self._inputs_like(node_obj)
        if same:
            node_obj.nodeKey = same[0].nodeKey
        elif not node_obj.compute_key():
            source = ",".join(
                f"{type(item).__name__.lower()}:{item.nodeKey}" for item in self._inputs
            )
            # Without even a name, the same data is the same person
            name = (
                node_obj.nodeLabel
                or sha256(node_obj.model_dump_json().encode()).hexdigest()
            )
            node_obj.nodeKey = f"{name}|{source}"

    def create_relationship(
        self,
        from_obj: BaseModel,
        to_obj: BaseModel,
        rel_label: str = "IS_RELATED_TO",
    ) -> None:
        """
        Create a relationship between two nodes.

        Best Practice - Use Pydantic objects directly:
            ```python
            self.create_relationship(individual, domain, "HAS_DOMAIN")
            self.create_relationship(email, breach, "FOUND_IN_BREACH")
            ```

        Args:
            from_obj: Either a Pydantic object (source) or source node label
            to_obj: Either a Pydantic object (target) or source node key property
            rel_label: Either relationship type (Pydantic) or source node key value
        """
        self._set_key(from_obj)
        self._set_key(to_obj)
        self._graph_service.create_relationship(
            from_obj=from_obj, to_obj=to_obj, rel_label=rel_label
        )

    def log_graph_message(self, message: str) -> None:
        """
        Log a graph operation message.

        Args:
            message: Message to log
        """
        self._graph_service.log_graph_message(message)

    @property
    def graph_service(self) -> GraphService:
        """
        Get the graph service instance.

        Returns:
            GraphService instance for advanced operations
        """
        return self._graph_service
