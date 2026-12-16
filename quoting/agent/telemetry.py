"""OpenTelemetry tracing, sent to a local Phoenix server. Off unless setup_tracing() is called.

Until setup_tracing() runs, `tracer` is OpenTelemetry's no-op default: the spans in
loop.py cost nothing and go nowhere, so tests and plain runs need no server.
"""

from opentelemetry import trace

tracer = trace.get_tracer("freight-agents")


def setup_tracing() -> None:
    """Send spans to Phoenix on localhost:6006 and trace every Anthropic call automatically."""
    from phoenix.otel import register  # imported here: Phoenix is a dev dependency only

    # auto_instrument=True finds openinference-instrumentation-anthropic and patches the SDK,
    # so each messages.create (beta included) becomes an LLM span with no code from us.
    register(project_name="freight-agents", auto_instrument=True, batch=True, verbose=False)
