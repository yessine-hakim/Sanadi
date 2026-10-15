"""Helpers that prove a view's real output matches the serializer declared for its OpenAPI schema."""


def assert_conforms(case, serializer_cls, payload, many: bool = False) -> None:
    items = payload if many else [payload]
    declared = set(serializer_cls().fields)
    for item in items:
        undeclared = set(item) - declared
        case.assertFalse(undeclared, f"keys missing from {serializer_cls.__name__}: {sorted(undeclared)}")
        serializer = serializer_cls(data=item)
        case.assertTrue(serializer.is_valid(), serializer.errors)
