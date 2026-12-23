"""The CTX MCP server (stdio). AI apps start this program and call its tools.

Note: this file deliberately does not use `from __future__ import annotations`. The MCP library
reads the tools' type hints at runtime, so they must be real types, not strings.
"""

import sys
from typing import Any

from . import access, service
from .service import TOOL_NAMES  # noqa: F401  (re-exported for status checks)

INSTRUCTIONS = (
    "CTX saves and finds conversation context on this computer so work can continue in another AI app. "
    "For a full or budgeted handoff, call import_conversation with every message of the conversation in order "
    "(mark cut-off assistant messages 'interrupted': true, and important activity such as command results "
    "'important': true or role 'tool'); CTX keeps the full transcript. To pick up work in a new app, call "
    "load_context with mode 'auto' (full when it fits, otherwise budgeted), 'full', or 'budgeted'. "
    "If a budgeted handoff omits or shortens messages, call read_conversation_messages for the omitted ranges. "
    "For a plan-only handoff, call import_summary_conversation with every section filled in from what was actually said. "
    "CTX never reads chat history by itself: it saves only what is passed to it. "
    "The user must have allowed this app in the CTX dashboard."
)


def client_name(ctx: Any) -> str:
    """The calling app's self-reported name (an MCP client sends it when it connects)."""
    try:
        return access.normalize_app_name(ctx.session.client_params.clientInfo.name)
    except AttributeError:
        return access.UNKNOWN_APP


def create_server() -> Any:
    from mcp.server.fastmcp import Context, FastMCP  # imported late so the rest of CTX works without it

    mcp = FastMCP("ctx", instructions=INSTRUCTIONS)

    @mcp.tool()
    def import_summary_conversation(
        ctx: Context,
        project_id: str,
        source: str,
        title: str,
        idea: str,
        solution_approach: str,
        tech_stack: str,
        requirements_and_constraints: str,
        decisions_and_reasons: str,
        questions_and_answers: str,
        current_status: str,
        open_questions: str,
        next_steps: str,
        important_details: str,
        conversation_id: str = "",
    ) -> dict[str, Any]:
        """Save a structured summary of THIS conversation so the work can continue in another AI app.

        Write each section yourself from what was actually said. Do not invent anything, and say so
        where you are unsure. Every section is required; write 'Not discussed' if the conversation
        did not cover it. Be specific and complete: include names, versions, numbers and code names.
        questions_and_answers should list the user's questions with the answers that were given.
        'source' is the name of this app or model. Saving again with the same title replaces the earlier copy.
        """
        access.require(client_name(ctx), "import_summary_conversation")
        sections = {
            "idea": idea, "solution_approach": solution_approach, "tech_stack": tech_stack,
            "requirements_and_constraints": requirements_and_constraints,
            "decisions_and_reasons": decisions_and_reasons, "questions_and_answers": questions_and_answers,
            "current_status": current_status, "open_questions": open_questions,
            "next_steps": next_steps, "important_details": important_details,
        }
        return service.save_summary(project_id, source, title, conversation_id, sections)

    @mcp.tool()
    def load_context(
        ctx: Context,
        project_id: str,
        title: str = "",
        conversation_id: str = "",
        mode: str = "auto",
        budget_chars: int = service.DEFAULT_HANDOFF_BUDGET,
    ) -> dict[str, Any]:
        """Load saved context to continue work that started in another app (T3-style handoff).

        For a saved conversation, mode 'auto' returns every message intact when the whole handoff fits in
        budget_chars, and otherwise returns a budgeted selection prioritizing the original request, recent
        user and assistant messages, partial work from interrupted turns, and important activity such as
        command results. Use mode 'full' to request every message intact, or mode 'budgeted' to force the
        priority selection. When messages are omitted or shortened, the full transcript stays saved in CTX:
        call read_conversation_messages with the same project_id and conversation_id to read them.

        Returns the newest saved item in the project, or the one matching part of 'title' or an exact
        'conversation_id'. The text comes back to you here; nothing is copied to the clipboard or sent
        anywhere. It may be incomplete or out of date, so confirm key points with the user.
        """
        access.require(client_name(ctx), "load_context")
        return service.load_saved(
            project_id, title, conversation_id, mode=mode, budget_chars=budget_chars
        )

    @mcp.tool()
    def read_conversation_messages(
        ctx: Context,
        project_id: str,
        title: str = "",
        conversation_id: str = "",
        start: int = 1,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Read a numbered slice of a saved conversation, for messages a budgeted handoff left out.

        Messages are numbered from 1. Pass start and limit to page through the full transcript; the
        result includes total_messages, end, has_more and next_start. This reads stored history only;
        it writes nothing and copies nothing to the clipboard.
        """
        access.require(client_name(ctx), "read_conversation_messages")
        return service.read_conversation_messages(
            project_id, title, conversation_id, start=start, limit=limit
        )

    @mcp.tool()
    def list_saved_context(ctx: Context, project_id: str = "") -> dict[str, Any]:
        """List saved projects, or the saved items inside one project. Use it to find the right project_id or title."""
        access.require(client_name(ctx), "list_saved_context")
        return service.list_saved(project_id)

    @mcp.tool()
    def import_conversation(
        ctx: Context,
        project_id: str,
        source: str,
        conversation_id: str,
        title: str,
        messages: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Save conversation messages exactly as supplied, for a full or budgeted (T3-style) handoff.

        Saves ONLY the messages passed here; it cannot read chat history on its own, and hidden reasoning,
        raw tool-call state, and attachments are not added unless you put their text in a message.
        Each message is {"role": "user" | "assistant" | "system" | "tool", "content": "text"}, with optional
        "interrupted": true for partial work from a cut-off assistant turn and "important": true for
        important activity such as command results (role "tool" also counts). CTX stores the full transcript
        for search and read_conversation_messages; load_context sends it in full when it fits in the budget,
        or a budgeted selection when it is long. Saving the same project, source and conversation_id again
        replaces the earlier copy.
        """
        access.require(client_name(ctx), "import_conversation")
        return service.import_messages(project_id, source, conversation_id, title, messages)

    @mcp.tool()
    def search_context(ctx: Context, project_id: str, query: str, limit: int = 5) -> dict[str, Any]:
        """Search saved context in one project and return matching excerpts.

        Results are historical excerpts, not full transcripts. Use load_context to read a whole saved item.
        This does not copy anything to the clipboard or send text to another app.
        """
        access.require(client_name(ctx), "search_context")
        result = service.search_saved(project_id, query, limit)
        for item in result["results"]:
            item.pop("excerpt_parts", None)
            item.pop("message_id", None)
        return result

    return mcp


def main() -> None:
    try:
        server = create_server()
    except ImportError:
        print(
            "CTX needs the 'mcp' package to run as an MCP server. "
            "Install it with: python -m pip install -e .",
            file=sys.stderr,
        )
        raise SystemExit(1)
    server.run()  # stdio transport; stdout belongs to the protocol, so CTX prints nothing there


if __name__ == "__main__":
    main()
