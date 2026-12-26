from typing import ClassVar, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field


class FlowsintType(BaseModel):
    """Base class for all Flowsint entity types with nodeLabel support.
    nodeLabel is optional but computed at definition time.

    All classes that inherit from FlowsintType must be decorated with @flowsint_type
    to be registered in the global TYPE_REGISTRY and accessed by their class name.

    Usage:
        from flowsint_types.registry import flowsint_type

        @flowsint_type
        class Domain(FlowsintType):
            domain: str
    """

    nodeLabel: Optional[str] = Field(
        None,
        description="UI-readable label for this entity, the one used on the graph.",
        title="Label",
    )

    nodeKey: Optional[str] = Field(
        None,
        description="What identifies this entity in a graph. Set when it is read "
        "from a graph or has no identity of its own, see compute_key().",
        title="Key",
    )

    # Fields that identify an entity together. By default the primary field.
    identity_fields: ClassVar[Tuple[str, ...]] = ()

    def compute_key(self) -> Optional[str]:
        """The key by which nodes of this type are the same entity.

        Unlike nodeLabel it does not change with the presentation. None means
        that the data does not identify the entity, like the name of a person.
        """
        names = self.identity_fields or [
            name
            for name, field in type(self).model_fields.items()
            if isinstance(field.json_schema_extra, dict)
            and field.json_schema_extra.get("primary")
        ]
        values = [getattr(self, name, None) for name in names]
        parts = [
            (value.compute_key() or "")
            if isinstance(value, FlowsintType)
            else str(value if value is not None else "").strip()
            for value in values
        ]
        return "|".join(parts) if any(parts) else self.nodeLabel

    # Allow extra keys to support additional properties from the user
    model_config = ConfigDict(extra="allow")
