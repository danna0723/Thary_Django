"""Endpoint del asistente (antes app/routes/asistente.py en Flask). Solo se
enruta si settings.ASISTENTE_HABILITADO (ver config/urls.py)."""

import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from asistente.services import AsistenteNoDisponibleError, preguntar_asistente

MENSAJE_MAX = 1000
HISTORIAL_MAX_TURNOS = 10
TURNO_MAX = 2000


def _limpiar_historial(historial_crudo):
    """Se queda solo con los últimos turnos con role "user"/"assistant" y
    contenido de texto; lo que venga en otro formato se descarta."""
    if not isinstance(historial_crudo, list):
        return []
    limpio = []
    for turno in historial_crudo[-HISTORIAL_MAX_TURNOS:]:
        if not isinstance(turno, dict):
            continue
        role = turno.get("role")
        contenido = turno.get("content")
        if role in ("user", "assistant") and isinstance(contenido, str) and contenido.strip():
            limpio.append({"role": role, "content": contenido.strip()[:TURNO_MAX]})
    return limpio


# Cada pregunta ocupa al modelo local (Ollama) varios segundos: 20 por minuto
# por usuario alcanza para conversar y evita que alguien sature el LLM. Al
# pasarse, handler403 (core.views.limite_excedido) responde 429 con
# Retry-After. Solo aplica si el asistente está habilitado (si no, la ruta
# ni existe; ver config/urls.py).
@login_required
@ratelimit(key="user_or_ip", rate="20/m", method="POST", block=True)
@require_POST
def mensaje(request):
    try:
        datos = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    texto = datos.get("mensaje")
    texto = texto.strip() if isinstance(texto, str) else ""

    if not texto:
        return JsonResponse({"error": "Escribe una pregunta."}, status=400)
    if len(texto) > MENSAJE_MAX:
        return JsonResponse({"error": "El mensaje es demasiado largo."}, status=400)

    try:
        respuesta = preguntar_asistente(texto, _limpiar_historial(datos.get("historial")))
    except AsistenteNoDisponibleError as e:
        return JsonResponse({"error": str(e)}, status=503)

    return JsonResponse({"respuesta": respuesta})
