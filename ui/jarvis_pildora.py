"""Píldora flotante de Jarvis (1.7.28): presencia sin estorbar.

Ventana pequeña de PySide6, siempre encima, sin marco y translúcida
sobria, que enseña waveform + subtítulos en vivo (Mateo/Jarvis) y el
estado por color mientras Jarvis está en marcha y la ventana
principal no está al frente. Clic = expandir al HUD (trae MATEO al
frente en la página Jarvis); arrastrar = moverla; × = ocultarla esta
sesión. En Ajustes se puede desactivar del todo o hacerla
click-through (los clics la atraviesan: ya no se puede pulsar para
expandir, y así se explica en Ajustes).

Esta ventana NO captura audio ni abre el micrófono: solo pinta el
snapshot que el backend ya emite (`micLevel`, `partial`, historial).
Si Jarvis está parado, el backend la oculta; la píldora por sí sola
no escucha nada. Sin degradados, sin assets de terceros: todo se
pinta con QPainter y las fuentes locales Orbitron/Rajdhani (OFL,
empaquetadas en assets/fonts; si faltan, cae a la fuente del sistema).
"""
from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics,
                           QPainter, QPen)
from PySide6.QtWidgets import QApplication, QWidget

from services.jarvis_hud import TEMAS, color_por_estado, tema_valido

ANCHO = 384
ALTO = 104
MARGEN_PANTALLA = 22
BARRAS = 30

ETIQUETAS = {
    'parado': 'PARADO',
    'esperando': 'ESPERANDO «MATEO»',
    'escuchando': 'ESCUCHANDO',
    'transcribiendo': 'TRANSCRIBIENDO',
    'pensando': 'PENSANDO',
    'hablando': 'HABLANDO',
    'error': 'ALERTA',
}

_fuentes_cargadas = False


def _cargar_fuentes():
    """Registra Orbitron/Rajdhani locales una sola vez. Busca en el
    árbol fuente y en el empaquetado PyInstaller (_MEIPASS/_internal).
    Si no están, no pasa nada: QFont cae a la fuente del sistema."""
    global _fuentes_cargadas
    if _fuentes_cargadas:
        return
    _fuentes_cargadas = True
    candidatos = [Path(__file__).resolve().parents[1] / 'assets' / 'fonts']
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        candidatos.append(Path(meipass) / 'assets' / 'fonts')
    if getattr(sys, 'frozen', False):
        candidatos.append(
            Path(sys.executable).resolve().parent / '_internal'
            / 'assets' / 'fonts')
    for carpeta in candidatos:
        if not carpeta.is_dir():
            continue
        for nombre in ('Orbitron.ttf', 'Rajdhani-Regular.ttf',
                       'Rajdhani-SemiBold.ttf', 'Rajdhani-Bold.ttf'):
            ruta = carpeta / nombre
            if ruta.is_file():
                QFontDatabase.addApplicationFont(str(ruta))
        return


class PildoraJarvis(QWidget):
    """La píldora. `on_expandir` y `on_ocultar` son callbacks del
    backend/ventana; la píldora no conoce la app."""

    def __init__(self, on_expandir=None, on_ocultar=None):
        super().__init__(None)
        _cargar_fuentes()
        self._on_expandir = on_expandir
        self._on_ocultar = on_ocultar
        self._estado = 'parado'
        self._error = ''
        self._sin_modelo = False
        self._tema = 'cian'
        self._nivel = 0.0
        self._historial_nivel = deque([0.0] * BARRAS, maxlen=BARRAS)
        self._mateo = ''
        self._jarvis = ''
        self._indicador = ''  # [1.7.30] dictado/cámara
        self._fase = 0.0
        self._movida = False
        self._arrastre_desde = None
        self._arrastrando = False
        self._click_through = False

        self.setWindowTitle('Jarvis')
        self.setFixedSize(ANCHO, ALTO)
        self._aplicar_flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # No robar el foco al aparecer: Mateo puede estar en un juego
        # o escribiendo en otra app.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setToolTip('Jarvis · clic para abrir el HUD · '
                        'arrastra para moverla')

    # ---------------------------------------------------------- ventana
    def _aplicar_flags(self):
        flags = (Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.Tool)
        if self._click_through:
            # Qt lo permite sin romper nada: la ventana deja de
            # recibir ratón. A cambio no se puede pulsar ni mover.
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def set_click_through(self, activo):
        activo = bool(activo)
        if activo == self._click_through:
            return
        self._click_through = activo
        visible = self.isVisible()
        self._aplicar_flags()
        if visible:
            self.show()

    @property
    def click_through(self):
        return self._click_through

    def colocar_abajo_derecha(self):
        """Esquina inferior derecha del área útil (sobre la barra de
        tareas), salvo que Mateo ya la haya movido a mano."""
        if self._movida:
            return
        pantalla = QApplication.primaryScreen()
        if pantalla is None:
            return
        area = pantalla.availableGeometry()
        self.move(area.right() - ANCHO - MARGEN_PANTALLA + 1,
                  area.bottom() - ALTO - MARGEN_PANTALLA + 1)

    def mostrar(self):
        self.colocar_abajo_derecha()
        if not self.isVisible():
            self.show()
        self.raise_()

    # ------------------------------------------------------------ datos
    def actualizar(self, snapshot, tema='cian'):
        """Pinta un snapshot del backend. No captura audio: el nivel
        y los subtítulos vienen medidos/transcritos de fuera."""
        snapshot = snapshot or {}
        self._estado = str(snapshot.get('state') or 'parado')
        self._error = str(snapshot.get('error') or '')
        faltas = snapshot.get('missing') or []
        self._sin_modelo = any(
            isinstance(f, dict) and f.get('code') == 'sin_modelo'
            for f in faltas)
        self._tema = tema_valido(tema)
        try:
            nivel = float(snapshot.get('micLevel') or 0.0)
        except (TypeError, ValueError):
            nivel = 0.0
        self._nivel = min(1.0, max(0.0, nivel))
        self._historial_nivel.append(self._nivel)
        historial = snapshot.get('history') or []
        ultimo_usuario = ''
        ultimo_jarvis = ''
        for turno in reversed(historial):
            if not isinstance(turno, dict):
                continue
            if turno.get('role') == 'user' and not ultimo_usuario:
                ultimo_usuario = str(turno.get('text') or '')
            if turno.get('role') == 'assistant' and not ultimo_jarvis:
                ultimo_jarvis = str(turno.get('text') or '')
            if ultimo_usuario and ultimo_jarvis:
                break
        parcial = str(snapshot.get('partial') or '').strip()
        self._mateo = parcial or ultimo_usuario
        self._jarvis = ultimo_jarvis
        # [1.7.30] Indicador visible: dictado grabando y/o cámara
        # de gestos encendida, desde el snapshot real.
        partes = []
        dictado = snapshot.get('dictado') or {}
        if dictado.get('estado') == 'grabando':
            partes.append('DICTANDO')
        elif dictado.get('estado') == 'transcribiendo':
            partes.append('DICTADO…')
        gestos = snapshot.get('gestos') or {}
        if gestos.get('camara_encendida'):
            partes.append('CÁMARA')
        self._indicador = ' · '.join(partes)
        self._fase = (self._fase + 14.0) % 360.0
        self.update()

    # ------------------------------------------------------------ ratón
    def _rect_cerrar(self):
        return QRectF(ANCHO - 34, 8, 26, 26)

    def mousePressEvent(self, evento):
        if evento.button() == Qt.MouseButton.LeftButton:
            self._arrastre_desde = evento.globalPosition().toPoint()
            self._arrastrando = False
            self._posicion_inicial = self.pos()
        super().mousePressEvent(evento)

    def mouseMoveEvent(self, evento):
        if self._arrastre_desde is None:
            return
        delta = evento.globalPosition().toPoint() - self._arrastre_desde
        if not self._arrastrando and delta.manhattanLength() < 6:
            return
        self._arrastrando = True
        self._movida = True
        self.move(self._posicion_inicial + delta)

    def mouseReleaseEvent(self, evento):
        if evento.button() != Qt.MouseButton.LeftButton:
            return
        era_arrastre = self._arrastrando
        self._arrastre_desde = None
        self._arrastrando = False
        if era_arrastre:
            return
        if self._rect_cerrar().contains(evento.position()):
            self.hide()
            if self._on_ocultar is not None:
                self._on_ocultar()
            return
        if self._on_expandir is not None:
            self._on_expandir()

    # ------------------------------------------------------------ pintar
    def paintEvent(self, _evento):
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        color_estado = QColor(color_por_estado(
            self._estado, error=self._error,
            sin_modelo=self._sin_modelo))
        acento = QColor(TEMAS[self._tema]['acento'])

        fondo = QRectF(0.5, 0.5, ANCHO - 1, ALTO - 1)
        pintor.setPen(QPen(QColor(color_estado.red(), color_estado.green(),
                                  color_estado.blue(), 110), 1))
        pintor.setBrush(QColor(7, 11, 16, 236))
        pintor.drawRoundedRect(fondo, 18, 18)

        # Brackets de esquina (el mismo lenguaje que el HUD).
        pintor.setPen(QPen(QColor(acento.red(), acento.green(),
                                  acento.blue(), 170), 1.6))
        for x, y, dx, dy in ((10, 10, 1, 1), (ANCHO - 10, 10, -1, 1),
                             (10, ALTO - 10, 1, -1),
                             (ANCHO - 10, ALTO - 10, -1, -1)):
            pintor.drawLine(QPoint(x, y), QPoint(x + 13 * dx, y))
            pintor.drawLine(QPoint(x, y), QPoint(x, y + 13 * dy))

        # Mini-núcleo: anillo con arco según el nivel real + punto.
        centro = QPoint(42, 52)
        pintor.setBrush(Qt.BrushStyle.NoBrush)
        pintor.setPen(QPen(QColor(157, 180, 192, 70), 2))
        pintor.drawEllipse(centro, 21, 21)
        pintor.setPen(QPen(color_estado, 3, Qt.PenStyle.SolidLine,
                           Qt.PenCapStyle.RoundCap))
        barrido = int(70 + self._nivel * 250)
        pintor.drawArc(QRectF(centro.x() - 21, centro.y() - 21, 42, 42),
                       int(-self._fase * 16), -barrido * 16)
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(color_estado)
        radio_punto = 4 + self._nivel * 3
        pintor.drawEllipse(QRectF(centro.x() - radio_punto,
                                  centro.y() - radio_punto,
                                  radio_punto * 2, radio_punto * 2))

        # Cabecera: JARVIS (Orbitron) + estado por color.
        fuente_titulo = QFont('Orbitron', 10)
        fuente_titulo.setWeight(QFont.Weight.Bold)
        fuente_titulo.setLetterSpacing(
            QFont.SpacingType.AbsoluteSpacing, 2.2)
        pintor.setFont(fuente_titulo)
        pintor.setPen(QColor(232, 244, 248))
        pintor.drawText(QRectF(76, 12, 130, 20),
                        Qt.AlignmentFlag.AlignLeft
                        | Qt.AlignmentFlag.AlignVCenter, 'JARVIS')
        etiqueta = (self._indicador or
                    ('ALERTA' if self._error
                    else 'SIN MODELO' if self._sin_modelo
                    else ETIQUETAS.get(self._estado, self._estado.upper())))
        fuente_estado = QFont('Rajdhani', 11)
        fuente_estado.setWeight(QFont.Weight.DemiBold)
        fuente_estado.setLetterSpacing(
            QFont.SpacingType.AbsoluteSpacing, 1.4)
        pintor.setFont(fuente_estado)
        pintor.setPen(color_estado)
        pintor.drawText(QRectF(196, 12, ANCHO - 196 - 38, 20),
                        Qt.AlignmentFlag.AlignRight
                        | Qt.AlignmentFlag.AlignVCenter, etiqueta)

        # Waveform: historial real de micLevel.
        x0, y_centro, ancho_barras = 76, 44, ANCHO - 76 - 24
        paso = ancho_barras / BARRAS
        pintor.setPen(Qt.PenStyle.NoPen)
        for i, valor in enumerate(self._historial_nivel):
            alto = 3 + valor * 19
            alfa = int(70 + valor * 185)
            pintor.setBrush(QColor(color_estado.red(),
                                   color_estado.green(),
                                   color_estado.blue(), alfa))
            pintor.drawRoundedRect(
                QRectF(x0 + i * paso + 1, y_centro - alto / 2,
                       max(2.0, paso - 2.4), alto), 1.6, 1.6)

        # Subtítulos en vivo: Mateo arriba, Jarvis debajo.
        fuente_sub = QFont('Rajdhani', 13)
        fuente_sub.setWeight(QFont.Weight.Medium)
        pintor.setFont(fuente_sub)
        metricas = QFontMetrics(fuente_sub)
        ancho_texto = ANCHO - 76 - 24
        lineas = (
            ('Mateo', self._mateo, QColor(157, 180, 192)),
            ('Jarvis', self._jarvis or self._error, acento),
        )
        for indice, (quien, texto, color_quien) in enumerate(lineas):
            y = 60 + indice * 20
            pintor.setPen(color_quien)
            pintor.drawText(QRectF(76, y, 52, 19),
                            Qt.AlignmentFlag.AlignLeft
                            | Qt.AlignmentFlag.AlignVCenter, quien)
            pintor.setPen(QColor(232, 244, 248) if texto
                          else QColor(120, 138, 150))
            visible = metricas.elidedText(
                texto or '—', Qt.TextElideMode.ElideRight,
                ancho_texto - 56)
            pintor.drawText(QRectF(130, y, ancho_texto - 56, 19),
                            Qt.AlignmentFlag.AlignLeft
                            | Qt.AlignmentFlag.AlignVCenter, visible)

        # Cerrar (ocultar esta sesión).
        rect = self._rect_cerrar()
        pintor.setPen(QPen(QColor(157, 180, 192, 190), 1.6,
                           Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx, cy = rect.center().x(), rect.center().y()
        pintor.drawLine(QPoint(int(cx - 4), int(cy - 4)),
                        QPoint(int(cx + 4), int(cy + 4)))
        pintor.drawLine(QPoint(int(cx + 4), int(cy - 4)),
                        QPoint(int(cx - 4), int(cy + 4)))
        pintor.end()
