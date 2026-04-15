"""HTTP layer utilities — response formatters and route helpers."""

from .formatters import (
    format_registration_response,
    format_chat_response,
    format_chat_response_from_status,
    format_sse_event,
    format_error_response,
    format_success_response,
    list_response,
    health_response,
    iter_text_chunks,
)
from .routes import (
    handle_service_errors,
    handle_not_found,
    health_response as route_health_response,
    validate_file_extension,
    validate_file_extensions,
    parse_metadata_json,
    cleanup_temp_file,
    cleanup_temp_dir,
    save_uploaded_file_to_temp,
    run_in_thread,
    success_response,
    list_response as route_list_response,
    format_error_response as route_format_error_response,
)

__all__ = [
    # Formatters
    "format_registration_response",
    "format_chat_response",
    "format_chat_response_from_status",
    "format_sse_event",
    "format_error_response",
    "format_success_response",
    "list_response",
    "health_response",
    "iter_text_chunks",
    # Route helpers
    "handle_service_errors",
    "handle_not_found",
    "route_health_response",
    "validate_file_extension",
    "validate_file_extensions",
    "parse_metadata_json",
    "cleanup_temp_file",
    "cleanup_temp_dir",
    "save_uploaded_file_to_temp",
    "run_in_thread",
    "success_response",
]
