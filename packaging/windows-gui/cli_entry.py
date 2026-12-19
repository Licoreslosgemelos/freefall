"""freefall-cli.exe: el trabajador de la ventana y la línea de comandos (PyInstaller, con consola)."""

from freefall.gui.worker import frozen_cli_main

raise SystemExit(frozen_cli_main())
