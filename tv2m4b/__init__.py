"""tv2m4b – Hörbuchgenerator aus Fernsehsendungen des öffentlich-rechtlichen Rundfunks.

Das Paket enthält die gesamte Programmlogik. Die GUI liegt im Unterpaket
``tv2m4b.gui``; alle übrigen Module sind GUI-unabhängig und damit auch
einzeln testbar.
"""

#: Programmversion – wird in Metadaten (©too) und im Fenstertitel verwendet.
__version__ = "0.3.5"

#: Kurzname, z. B. für Dateinamen und den Schlüsselbund-Dienstnamen.
APP_NAME = "tv2m4b"

#: Langname für Fenstertitel und Dokumentation.
APP_LONG_NAME = "Hörbuchgenerator aus Fernsehsendungen des öffentlich-rechtlichen Rundfunks"
