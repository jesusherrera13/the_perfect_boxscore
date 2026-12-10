"""Nombre, versión y datos de compilación de la aplicación."""
from __future__ import annotations

APP_NAME = "The Perfect Boxscore"
APP_VERSION = "1.0"
SITE_URL = "https://www.eljuegoperfecto.com"
BUILD_PLACE = "Mazatlán, Sinaloa"
# Usuario que aparece ya escrito en el login (se puede cambiar ahí mismo).
DEFAULT_LOGIN_USER = "luisfran301@gmail.com"

try:  # lo escribe packaging/*/build al generar el ejecutable
    from boxscore._build_info import BUILD_DATE
except ImportError:  # corriendo desde el código fuente
    BUILD_DATE = None


def build_text() -> str:
    """Leyenda de compilación para la ventana «Acerca de»."""
    if BUILD_DATE is None:
        return "Versión de desarrollo (sin compilar)"
    return f"Fecha de compilación del ejecutable: {BUILD_PLACE} {BUILD_DATE}"
