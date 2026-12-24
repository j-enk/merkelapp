"""MCP: lets Claude make labels, and print them when the user has allowed it. Served at /mcp by the normal server.

Needs the MCP SDK, which is an extra: pip install "merkelapp[mcp]". The tools do the same as the API (labels.py). A key is
always needed (access.py), also on this computer. Print permission belongs to the key and is checked here, not left to
Claude; showing the label and waiting for a yes is asked of Claude in the texts below, which it normally follows.

Everything the tools return (label texts, titles in the history, pictures) is sent to Anthropic as part of the chat.
"""
# no `from __future__ import annotations` here: the SDK reads the types of the tools, and they are imported in build()
import asyncio
import io
import json
from typing import Optional

from . import icons, keys, store
from . import labels as making

INSTRUCTIONS = """Makes labels on the user's Brother P-touch printer at home. Answer in the user's language.
1. Call list_templates first: it also gives the user's own rules for labels. Prefer a template that fits; fill in its
   fields and do not invent another look. Without a fitting template use plain text, short, at most two lines.
2. If it is unclear what should be on the label (one label for the drawer, or one per size?), ask before making it.
3. Call make_labels. Look at the picture yourself, tell the user what each label says, and ALWAYS give them the link:
   they may not see the picture. Say which facts you looked up or know yourself, so that they can be checked.
4. Print only after the user has said yes to exactly these labels. If anything changes, make and show them again."""


def available() -> bool:
    """Is the MCP SDK installed?"""
    try:
        import mcp.server.mcpserver  # noqa: F401
        return True
    except ImportError:
        return False


def build(app):
    """The MCP server for the FastAPI app `app` (uses its printer and drafts). Returns (server, routes to add)."""
    from mcp.server.mcpserver import Context, Image, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.server.transport_security import TransportSecuritySettings
    from mcp.types import ToolAnnotations

    server = MCPServer("merkelapp", instructions=INSTRUCTIONS, log_level="WARNING")
    read_only = ToolAnnotations(read_only_hint=True)

    async def run(fn, *args, **kw):
        """In a thread (rendering and printing take time); errors for the user go to Claude as they are."""
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        except (making.LabelError, RuntimeError, ValueError) as e:
            raise ToolError(str(e)) from e

    @server.tool(annotations=read_only, description="Printer state: connected, loaded tape width in mm and colours, errors.")
    async def printer_status() -> str:
        return json.dumps(await run(app.state.printer.poll), ensure_ascii=False)

    @server.tool(annotations=read_only, description="The user's rules for labels, and the templates with the fields to fill in. Call this first.")
    async def list_templates() -> str:
        return json.dumps({"rules": keys.rules(), "templates": await run(making.template_list)}, ensure_ascii=False)

    @server.tool(annotations=read_only, description="Find icons by a word (Norwegian or English). Returns names such as mdi:screwdriver.")
    async def search_icons(query: str) -> str:
        return json.dumps([i["ref"] for i in await run(icons.search, query, None, 20)])

    @server.tool(annotations=read_only, description=(
        "Labels printed before (id and text), newest first. Use an id as `history` in make_labels to make one that looks the same."))
    async def search_history(query: str = "") -> str:
        hits = await run(store.history, query, 20)
        return json.dumps([{k: e.get(k) for k in ("id", "title", "tape", "segments")} for e in hits], ensure_ascii=False)

    @server.tool(description=(
        "Make one or more labels and get a picture. Nothing is printed. labels: one object per label. With `template` (id or "
        "title): {\"values\": {field: text}}, all fields. Without: {\"text\", \"qr\", \"barcode\", \"icon\"}, any of them; "
        "\\n in text starts a new line. icon: a name from search_icons or a word; it also replaces the icon of a template. "
        "history: id of an earlier label to copy with another text. tape_mm: leave out to use the loaded tape. "
        "Returns the id for print_labels, a link where the user can see, change and print the labels, and findings of "
        "the print check, which you should fix or mention."))
    async def make_labels(ctx: Context, labels: list[dict], template: Optional[str] = None, history: Optional[str] = None,
                          tape_mm: Optional[int] = None):
        body = {"labels": labels, "template": template, "history": history, "tape": tape_mm}
        info = await run(app.state.drafts.make, body, app.state.printer.status)
        buf = io.BytesIO()
        making.sheet(app.state.drafts.get(info["id"])["images"]).save(buf, "PNG")
        info["link"] = f"{ctx.request_context.request.base_url}?etikett={info['id']}"
        return [json.dumps(info, ensure_ascii=False), Image(data=buf.getvalue(), format="png")]

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False), description=(
        "Print labels from make_labels on real tape. Only after the user has seen exactly these labels (picture or link) and "
        "said yes to printing them. again: true only when the user asks for the same labels once more. If printing is not "
        "allowed for this key, give the user the link: they can print from there."))
    async def print_labels(ctx: Context, id: str, copies: int = 1, again: bool = False) -> str:
        if not ctx.request_context.request.state.key["print"]:
            raise ToolError("Denne nøkkelen har ikke lov til å skrive ut. Brukeren kan skrive ut fra lenken til etiketten, "
                            "eller tillate utskrift i Merkelapp under menyen → «Claude og kommandolinje».")
        return await run(app.state.drafts.print, id, app.state.printer, copies, again)

    # every request stands alone and gets one JSON answer. Access (key, origin) is checked by AccessMiddleware
    sub = server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return server, sub.routes
