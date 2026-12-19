"""Freefall para Windows: ventana gráfica, voz y atajo global.

La ventana (`app.py`) no ejecuta el agente en su propio proceso: lanza
`freefall run` en un proceso trabajador (`worker.py`) y habla con él por
stdin/stdout. Así la ventana sigue respondiendo, el botón Detener puede
cortar una ejecución y las confirmaciones de seguridad se preguntan con un
cuadro de diálogo en lugar de la terminal.
"""
