from pydantic import TypeAdapter

from app.events import TierCreated, TierDeleted, TierEvent, TierUpdated

TIER_EVENTS_EXCHANGE = "events.tiers"

# The message type (the name of the event class) -> how its JSON is written and read.
_ADAPTERS: dict[str, TypeAdapter] = {
    event_class.__name__: TypeAdapter(event_class)
    for event_class in (TierCreated, TierUpdated, TierDeleted)
}


def encode_event(event: TierEvent) -> tuple[str, bytes]:
    """The message type and the JSON body of an event."""
    event_type = type(event).__name__
    return event_type, _ADAPTERS[event_type].dump_json(event)


def decode_event(event_type: str, body: bytes) -> TierEvent:
    """Raises KeyError for an unknown type and ValidationError for a wrong body."""
    return _ADAPTERS[event_type].validate_json(body)
