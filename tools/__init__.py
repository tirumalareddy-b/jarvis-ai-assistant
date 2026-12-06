def load_all() -> None:
    """Import every tool module so their @tool decorators register the tools."""
    from tools import (application_tools, archive_tools, browser_tools, email_tools,  # noqa: F401
                       file_tools, vscode_tools,
                       system_tools)
