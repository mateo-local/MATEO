EDITION = 'BETA'

# Las banderas describen lo que la interfaz actual ofrece de verdad. En RC9
# `voice` y `vision` decían True sin estar conectadas a nada; ahora ambas están
# implementadas y `safe_terminal` también es alcanzable desde Developer.
FEATURES = {
    'chat': True,
    'knowledge': True,
    'projects': True,
    'voice': True,
    'vision': True,
    'safe_terminal': True,
    'model_manager': True,
    'backups': True,
    'memory': True,
    'tasks': True,
    'tools': True,
    'local_api': True,
}


def enabled(name):
    return bool(FEATURES.get(name, False))


def describe():
    labels = {
        'chat': 'Chat local',
        'knowledge': 'Conocimiento local',
        'projects': 'Proyectos y editor',
        'voice': 'Lectura en voz alta',
        'vision': 'Análisis de imágenes',
        'safe_terminal': 'Terminal restringida',
        'model_manager': 'Gestor de modelos',
        'backups': 'Copias de seguridad',
        'memory': 'Memoria',
        'tasks': 'Tareas',
        'tools': 'Herramientas del modelo',
        'local_api': 'API local compatible con OpenAI',
    }
    return [{'key': key, 'label': labels.get(key, key), 'enabled': bool(value)}
            for key, value in FEATURES.items()]
