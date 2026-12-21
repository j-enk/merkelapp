"""Merkelapp: label maker for Brother P-touch printers with a web interface.

The label is an SVG document. The browser shows and edits it; the server renders the very same SVG to a 180 dpi
black/white image (resvg, no Qt) and sends it straight over USB (Brother raster commands, merkelapp/ptouch). A WebSocket carries
printer status to the browser and print jobs back. The server can run on the PC or on a small networked computer
(Raspberry Pi) the printer is plugged into.
"""
__version__ = "0.1.0"
