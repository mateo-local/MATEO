"""Todo subproceso de producción pasa por core.proceso (1.7.36, endurecido 1.7.37, 1.7.38 y 1.7.39).

Detector AST (P2 de la auditoría a 1.7.35, P2-01 de las re-auditorías a
1.7.36 y 1.7.37): falla si un callsite de producción lanza un subproceso
fuera del helper central, por CUALQUIERA de estas vías:
- directo: subprocess.run/Popen/call/check_* (también como referencia
  sin llamar, p. ej. pasar subprocess.run como callback);
- alias de módulo: import subprocess as sp; sp.Popen(...);
- import directo: from subprocess import run; run(...);
- dinámico: getattr(subprocess, 'run')(...) (también con nombre no
  literal: acceso dinámico a un lanzador no se puede probar seguro),
  __import__('subprocess'), importlib.import_module('subprocess'),
  vars(subprocess)['run'], subprocess.__dict__['run'],
  sys.modules['subprocess'].run, operator.attrgetter('run')(subprocess);
- alias de las funciones cargadoras/dinámicas mismas, propagados por
  asignación en cadena: cargar = importlib.import_module;
  cargar('subprocess').run(...), g = getattr; g(subprocess, 'run')(...),
  v = vars; v(subprocess)['run'](...), imp = __import__, e = eval;
- referencias dinámicas asignadas y usadas después:
  f = getattr(subprocess, nombre); f(...), d = vars(subprocess);
  d['run'](...), f = vars(subprocess)['run']; f(...);
- eval/exec con código que lanza, incluido import dinámico encadenado:
  eval("__import__('subprocess').run(['x'])"), exec con import_module,
  eval(compile(...)), código guardado en variable o concatenado; un
  eval/exec cuyo código no se puede resolver estáticamente también se
  marca, porque no se puede probar seguro;
- nombres de módulo/atributo resueltos desde variables y concatenación:
  nombre = 'sub' + 'process'; __import__(nombre).run(...);
- asignación de alias: lanzador = subprocess.run; lanzador(...),
  modulo = subprocess; modulo.run(...);
- os.system/os.popen/os.exec*/os.spawn*/os.posix_spawn (con alias e
  import directo igual que subprocess). os.startfile NO se marca: abre
  la app asociada a una ruta/URL ya validada, no crea consola; es la
  vía de Windows para abrir carpetas/enlaces y está revisada en
  control_pc/webstudio.
- map/filter con eval/exec/getattr sobre un iterable no literal:
  map(eval, codigos) ejecuta código no verificable estáticamente;
- módulo dinámico de nombre no resoluble usado como lanzador:
  x = importlib.import_module(modulo); x.run(...) (también
  getattr(x, 'run'), vars(x)['run'], x.__dict__['run']). Un
  getattr(x, nombre) con nombre no literal NO se marca: es la vía
  inocua de dependencias opcionales (core/knowledge_index.py);
- creationflags= suelto en el helper (cualquier valor, incluido 0 o
  CREATE_NO_WINDOW: la bandera la pone el helper, las extra se piden
  con flags_extra).

Plantillas de código generado (strings con código Python, p. ej. en
dev_agent): se parsean como Python y se exige sintácticamente que el
keyword creationflags del lanzamiento contenga CREATE_NO_WINDOW. Que el
texto aparezca en un argumento ajeno o después del lanzamiento NO vale.

Escaneo: TODO el árbol de producción (core, services, ui, scripts,
tools, runtime, plugin, installer, landing, assets, models, main.py y
cualquier .py futuro en la raíz o subcarpetas). Exclusiones, cada una
justificada:
- core/proceso.py: único lanzador autorizado, no exclusión ciega.
- tests/: no es producción ni viaja en el portable; las pruebas
  necesitan lanzar procesos para verificar la app.
- .venv/, node_modules/, __pycache__/, dist/, build/, capturas/:
  dependencias vendidas, artefactos generados y capturas; no son
  código de producción escrito en este repo.
- .git/: metadatos de control de versiones, no viaja en el ZIP fuente.
"""
import ast, pathlib, re, textwrap
ROOT = pathlib.Path(__file__).resolve().parents[1]
LANZADORES = ('run', 'Popen', 'call', 'check_output', 'check_call',
              'getoutput', 'getstatusoutput')
OS_LANZADORES = ('system', 'popen', 'posix_spawn', 'posix_spawnp') + tuple(
    f'{p}{s}' for p in ('exec', 'spawn') for s in ('l', 'le', 'lp', 'lpe',
                                                   'v', 've', 'vp', 'vpe'))
EXCLUIDAS = {'.venv', 'node_modules', '__pycache__', 'dist', 'build',
             'capturas', 'tests', '.git'}
BUILTINS = ('getattr', 'vars', 'eval', 'exec', 'compile', 'globals',
            'locals')
MODULOS = {'subprocess': 'subprocess', 'os': 'os', 'importlib': 'importlib',
           'sys': 'sys', 'operator': 'operator', 'builtins': 'builtins',
           'functools': 'functools', 'asyncio': 'asyncio', 'pty': 'pty',
           'core.proceso': 'helper', 'proceso': 'helper'}
ASYNCIO_LANZADORES = ('create_subprocess_exec', 'create_subprocess_shell')


class _Detector:
    """Resuelve alias/imports/asignaciones y marca lanzamientos.

    Tipos de una expresión (conjuntos, una variable puede acumular
    varios por ramas distintas):
      ('mod', clave) módulo conocido; ('lanz', clave) lanzador;
      ('dinamico', clave) acceso dinámico no probado seguro a un módulo
      lanzador; ('cargador',) __import__/import_module;
      ('cargador_dinamico',) posible import_module obtenido dinámicamente;
      ('builtin', nombre) getattr/vars/eval/exec/compile/globals/locals/
      attrgetter; ('builtin_dinamico',) posible builtin dinámico;
      ('dictmod', clave) vars(módulo)/módulo.__dict__;
      ('dictsys',) sys.modules; ('dictglobal',) globals()/vars();
      ('attrgetter_de', nombre|None); ('codigo', texto|None) compile();
      ('mod_dinamico',) módulo de nombre no resoluble.
    """

    def __init__(self, tree, nombre):
        self.nombre = nombre
        self.malos = []
        self.tipos_nombre = {}
        self.cadenas_nombre = {}
        self.definidos = {n.name for n in ast.walk(tree)
                          if isinstance(n, (ast.FunctionDef,
                                            ast.AsyncFunctionDef,
                                            ast.ClassDef))}
        self._recoger_imports(tree)
        self._recoger_asignaciones(tree)

    # ---------- registro de nombres ----------
    def _sumar(self, nombre, tipos):
        antes = self.tipos_nombre.setdefault(nombre, set())
        nuevos = set(tipos) - antes
        antes |= nuevos
        return bool(nuevos)

    def _sumar_cadena(self, nombre, valor):
        if valor is None:
            return False
        antes = self.cadenas_nombre.setdefault(nombre, set())
        if valor in antes:
            return False
        antes.add(valor)
        return True

    def _recoger_imports(self, tree):
        for nodo in ast.walk(tree):
            if isinstance(nodo, ast.Import):
                for a in nodo.names:
                    destino = a.asname or a.name.split('.')[0]
                    raiz = a.name.split('.')[0]
                    if a.name in MODULOS:
                        self._sumar(destino, {('mod', MODULOS[a.name])})
                    elif raiz in MODULOS and raiz != 'core':
                        # import importlib.util / os.path: la raíz queda
                        # accesible y es el módulo conocido.
                        self._sumar(destino, {('mod', MODULOS[raiz])})
                    elif a.name == 'core':
                        self._sumar(destino, {('mod', 'core')})
            elif isinstance(nodo, ast.ImportFrom):
                modulo = nodo.module or ''
                for a in nodo.names:
                    destino = a.asname or a.name
                    if modulo == 'subprocess' and a.name in LANZADORES:
                        self._sumar(destino, {('lanz', 'subprocess')})
                        self.malos.append(
                            f"{self.nombre}:{nodo.lineno} import directo de "
                            f"subprocess.{a.name}; usa core.proceso")
                    elif modulo == 'os' and a.name in OS_LANZADORES:
                        self._sumar(destino, {('lanz', 'os')})
                        self.malos.append(
                            f"{self.nombre}:{nodo.lineno} import directo de "
                            f"os.{a.name}; usa core.proceso")
                    elif modulo in ('core', '') and a.name == 'proceso':
                        self._sumar(destino, {('mod', 'helper')})
                    elif modulo in ('core.proceso', 'proceso') \
                            and a.name in ('run', 'Popen'):
                        self._sumar(destino, {('lanz', 'helper')})
                    elif modulo == 'importlib' and a.name == 'import_module':
                        self._sumar(destino, {('cargador',)})
                    elif modulo == 'builtins' and a.name in BUILTINS:
                        self._sumar(destino, {('builtin', a.name)})
                    elif modulo == 'builtins' and a.name == '__import__':
                        self._sumar(destino, {('cargador',)})
                    elif modulo == 'sys' and a.name == 'modules':
                        self._sumar(destino, {('dictsys',)})
                    elif modulo == 'operator' and a.name in ('attrgetter',
                                                             'methodcaller'):
                        self._sumar(destino, {('builtin', a.name)})
                    elif modulo == 'functools' and a.name == 'partial':
                        self._sumar(destino, {('builtin', 'partial')})
                    elif modulo == 'asyncio' and a.name in ASYNCIO_LANZADORES:
                        self._sumar(destino, {('lanz', 'asyncio')})
                        self.malos.append(
                            f"{self.nombre}:{nodo.lineno} import directo de "
                            f"asyncio.{a.name}; usa core.proceso")
                    elif modulo == 'pty' and a.name == 'spawn':
                        self._sumar(destino, {('lanz', 'pty')})
                        self.malos.append(
                            f"{self.nombre}:{nodo.lineno} import directo de "
                            "pty.spawn; usa core.proceso")
                    elif modulo in MODULOS and a.name in MODULOS:
                        self._sumar(destino, {('mod', MODULOS[a.name])})

    def _asignar(self, destino, valor):
        """Propaga tipos/cadenas de valor a un destino de asignación."""
        cambio = False
        if isinstance(destino, ast.Name):
            cambio |= self._sumar(destino.id, self.tipos(valor))
            cambio |= self._sumar_cadena(destino.id, self.cadena(valor))
        elif isinstance(destino, (ast.Tuple, ast.List)) \
                and isinstance(valor, (ast.Tuple, ast.List)) \
                and len(destino.elts) == len(valor.elts):
            for d, v in zip(destino.elts, valor.elts):
                cambio |= self._asignar(d, v)
        elif isinstance(destino, ast.Starred):
            cambio |= self._asignar(destino.value, valor)
        return cambio

    def _recoger_asignaciones(self, tree):
        for _ in range(8):
            cambio = False
            for nodo in ast.walk(tree):
                if isinstance(nodo, ast.Assign):
                    for destino in nodo.targets:
                        cambio |= self._asignar(destino, nodo.value)
                elif isinstance(nodo, ast.AnnAssign) and nodo.value:
                    cambio |= self._asignar(nodo.target, nodo.value)
                elif isinstance(nodo, ast.NamedExpr):
                    cambio |= self._asignar(nodo.target, nodo.value)
                elif isinstance(nodo, (ast.For, ast.AsyncFor)):
                    # for f in [lanzador, ...]: f hereda los tipos.
                    if isinstance(nodo.iter, (ast.List, ast.Tuple, ast.Set)):
                        for elt in nodo.iter.elts:
                            cambio |= self._asignar(nodo.target, elt)
                elif isinstance(nodo, ast.comprehension):
                    if isinstance(nodo.iter, (ast.List, ast.Tuple, ast.Set)):
                        for elt in nodo.iter.elts:
                            cambio |= self._asignar(nodo.target, elt)
            if not cambio:
                break

    # ---------- resolución de cadenas ----------
    def cadena(self, expr):
        """Valor str estáticamente resoluble de expr, o None."""
        if isinstance(expr, ast.Constant):
            if isinstance(expr.value, str):
                return expr.value
            if isinstance(expr.value, bytes):
                try:
                    return expr.value.decode('utf-8')
                except UnicodeDecodeError:
                    return None
            return None
        if isinstance(expr, ast.Name):
            valores = self.cadenas_nombre.get(expr.id, set())
            return next(iter(valores)) if len(valores) == 1 else None
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
            izq, der = self.cadena(expr.left), self.cadena(expr.right)
            return izq + der if izq is not None and der is not None else None
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mult):
            texto, veces = self.cadena(expr.left), expr.right
            if texto is not None and isinstance(veces, ast.Constant) \
                    and isinstance(veces.value, int) and 0 <= veces.value <= 4:
                return texto * veces.value
            return None
        if isinstance(expr, ast.JoinedStr):
            partes = []
            for v in expr.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    partes.append(v.value)
                elif isinstance(v, ast.FormattedValue):
                    parte = self.cadena(v.value)
                    if parte is None:
                        return None
                    partes.append(parte)
                else:
                    return None
            return ''.join(partes)
        if isinstance(expr, ast.IfExp):
            cuerpo, otro = self.cadena(expr.body), self.cadena(expr.orelse)
            return cuerpo if cuerpo is not None and cuerpo == otro else None
        if isinstance(expr, ast.Subscript):
            texto = self.cadena(expr.value)
            if texto is None or not isinstance(expr.slice, ast.Slice):
                return None
            def _indice(nodo):
                if nodo is None:
                    return None, True
                if isinstance(nodo, ast.Constant) \
                        and isinstance(nodo.value, int):
                    return nodo.value, True
                if isinstance(nodo, ast.UnaryOp) \
                        and isinstance(nodo.op, ast.USub) \
                        and isinstance(nodo.operand, ast.Constant) \
                        and isinstance(nodo.operand.value, int):
                    return -nodo.operand.value, True
                return None, False
            lo, ok1 = _indice(expr.slice.lower)
            hi, ok2 = _indice(expr.slice.upper)
            paso, ok3 = _indice(expr.slice.step)
            return texto[slice(lo, hi, paso)] if ok1 and ok2 and ok3 else None
        if isinstance(expr, ast.Call):
            func = expr.func
            if isinstance(func, ast.Name) and func.id == 'chr' \
                    and len(expr.args) == 1 \
                    and isinstance(expr.args[0], ast.Constant) \
                    and isinstance(expr.args[0].value, int):
                try:
                    return chr(expr.args[0].value)
                except ValueError:
                    return None
            if isinstance(func, ast.Attribute) and func.attr == 'join' \
                    and len(expr.args) == 1:
                sep = self.cadena(func.value)
                if sep is None:
                    return None
                iterable = expr.args[0]
                if isinstance(iterable, (ast.List, ast.Tuple)):
                    partes = [self.cadena(e) for e in iterable.elts]
                    if all(p is not None for p in partes):
                        return sep.join(partes)
                    return None
                # ''.join(chr(c) for c in [115, ...]) / ''.join(map(chr, []))
                codigos = None
                if isinstance(iterable, ast.GeneratorExp) \
                        and len(iterable.generators) == 1 \
                        and isinstance(iterable.generators[0].iter,
                                       (ast.List, ast.Tuple)):
                    codigos = [e.value for e in
                               iterable.generators[0].iter.elts
                               if isinstance(e, ast.Constant)
                               and isinstance(e.value, int)]
                elif isinstance(iterable, ast.Call) \
                        and isinstance(iterable.func, ast.Name) \
                        and iterable.func.id == 'map' \
                        and len(iterable.args) == 2 \
                        and isinstance(iterable.args[1], (ast.List, ast.Tuple)):
                    codigos = [e.value for e in iterable.args[1].elts
                               if isinstance(e, ast.Constant)
                               and isinstance(e.value, int)]
                if codigos:
                    try:
                        return sep.join(chr(c) for c in codigos)
                    except ValueError:
                        return None
                return None
            if isinstance(func, ast.Attribute) and func.attr == 'decode':
                base = func.value
                if isinstance(base, ast.Call) \
                        and isinstance(base.func, ast.Name) \
                        and base.func.id == 'bytes' and base.args \
                        and isinstance(base.args[0], (ast.List, ast.Tuple)):
                    try:
                        return bytes(e.value for e in base.args[0].elts
                                     if isinstance(e, ast.Constant)
                                     and isinstance(e.value, int)
                                     ).decode('utf-8')
                    except (ValueError, UnicodeDecodeError):
                        return None
                return self.cadena(base)
            if isinstance(func, ast.Attribute) and func.attr in (
                    'lower', 'upper', 'title', 'capitalize', 'swapcase',
                    'strip', 'lstrip', 'rstrip') and not expr.args:
                texto = self.cadena(func.value)
                return getattr(texto, func.attr)() if texto is not None \
                    else None
            if isinstance(func, ast.Attribute) and func.attr == 'replace' \
                    and len(expr.args) == 2:
                texto = self.cadena(func.value)
                viejo, nuevo = (self.cadena(expr.args[0]),
                                self.cadena(expr.args[1]))
                if texto is not None and viejo is not None \
                        and nuevo is not None:
                    return texto.replace(viejo, nuevo)
                return None
            if isinstance(func, ast.Attribute) and func.attr == 'format':
                texto = self.cadena(func.value)
                args = [self.cadena(a) for a in expr.args]
                if texto is not None and all(a is not None for a in args):
                    try:
                        return texto.format(*args)
                    except (IndexError, KeyError, ValueError):
                        return None
                return None
            if isinstance(func, ast.Name) and func.id == 'str' and expr.args:
                return self.cadena(expr.args[0])
        return None

    # ---------- tipos de expresiones ----------
    def _tipo_atributo_modulo(self, clave, attr):
        if clave == 'subprocess' and attr in LANZADORES:
            return {('lanz', 'subprocess')}
        if clave == 'os' and attr in OS_LANZADORES:
            return {('lanz', 'os')}
        if clave == 'helper' and attr in ('run', 'Popen'):
            return {('lanz', 'helper')}
        if clave == 'importlib' and attr == 'import_module':
            return {('cargador',)}
        if clave == 'operator' and attr in ('attrgetter', 'methodcaller'):
            return {('builtin', attr)}
        if clave == 'functools' and attr == 'partial':
            return {('builtin', 'partial')}
        if clave == 'asyncio' and attr in ASYNCIO_LANZADORES:
            return {('lanz', 'asyncio')}
        if clave == 'pty' and attr == 'spawn':
            return {('lanz', 'pty')}
        if attr == '__import__':
            return {('cargador',)}
        if attr == '__builtins__':
            return {('mod', 'builtins'), ('dictglobal',)}
        if clave == 'builtins' and attr in BUILTINS:
            return {('builtin', attr)}
        if clave == 'builtins' and attr == '__import__':
            return {('cargador',)}
        if clave == 'sys' and attr == 'modules':
            return {('dictsys',)}
        if clave == 'core' and attr == 'proceso':
            return {('mod', 'helper')}
        if attr == '__dict__':
            return {('dictmod', clave)}
        return set()

    def _tipo_clave_dict(self, tipo_dict, clave_texto):
        """Tipo de dict[clave] / dict.get(clave); clave_texto None = no
        resoluble estáticamente."""
        if tipo_dict[0] == 'dictmod':
            modulo = tipo_dict[1]
            if modulo == 'dinamico':
                if clave_texto in LANZADORES + OS_LANZADORES \
                        + ASYNCIO_LANZADORES or clave_texto is None:
                    return {('dinamico', 'dinamico')}
                if clave_texto == 'import_module':
                    return {('cargador_dinamico',)}
                return set()
            if modulo in ('subprocess', 'os'):
                lanzadores = LANZADORES if modulo == 'subprocess' \
                    else OS_LANZADORES
                if clave_texto in lanzadores:
                    return {('lanz', modulo)}
                return {('dinamico', modulo)} if clave_texto is None \
                    else set()
            if modulo == 'importlib':
                if clave_texto == 'import_module':
                    return {('cargador',)}
                return {('cargador_dinamico',)} if clave_texto is None \
                    else set()
            if modulo == 'builtins':
                if clave_texto in BUILTINS:
                    return {('builtin', clave_texto)}
                if clave_texto == '__import__':
                    return {('cargador',)}
                return {('builtin_dinamico',)} if clave_texto is None \
                    else set()
            if modulo == 'asyncio':
                if clave_texto in ASYNCIO_LANZADORES:
                    return {('lanz', 'asyncio')}
                return {('dinamico', 'asyncio')} if clave_texto is None \
                    else set()
            if modulo == 'pty':
                if clave_texto == 'spawn':
                    return {('lanz', 'pty')}
                return {('dinamico', 'pty')} if clave_texto is None else set()
            if modulo == 'helper' and clave_texto in ('run', 'Popen'):
                return {('lanz', 'helper')}
            return set()
        if tipo_dict[0] == 'dictsys':
            if clave_texto in MODULOS:
                return {('mod', MODULOS[clave_texto])}
            return {('mod_dinamico',)} if clave_texto is None else set()
        if tipo_dict[0] == 'dictglobal':
            if clave_texto in BUILTINS:
                return {('builtin', clave_texto)}
            if clave_texto == '__import__':
                return {('cargador',)}
            if clave_texto in MODULOS:
                return {('mod', MODULOS[clave_texto])}
            return {('builtin_dinamico',)} if clave_texto is None else set()
        return set()

    def tipos(self, expr):
        if isinstance(expr, ast.Name):
            resultado = set(self.tipos_nombre.get(expr.id, set()))
            if expr.id in BUILTINS and expr.id not in self.definidos:
                resultado.add(('builtin', expr.id))
            if expr.id == '__import__' and expr.id not in self.definidos:
                resultado.add(('cargador',))
            if expr.id == '__builtins__':
                resultado |= {('mod', 'builtins'), ('dictglobal',)}
            return resultado
        if isinstance(expr, ast.Attribute):
            resultado = set()
            for t in self.tipos(expr.value):
                if t[0] == 'mod':
                    resultado |= self._tipo_atributo_modulo(t[1], expr.attr)
                elif t == ('mod_dinamico',):
                    # x = import_module(modulo); x.run(...) puede ser
                    # subprocess: propagación conservadora solo cuando
                    # el atributo es un nombre lanzador conocido.
                    if expr.attr in LANZADORES + OS_LANZADORES \
                            + ASYNCIO_LANZADORES:
                        resultado.add(('dinamico', 'dinamico'))
                    elif expr.attr == '__dict__':
                        resultado.add(('dictmod', 'dinamico'))
                    elif expr.attr == 'import_module':
                        resultado.add(('cargador_dinamico',))
                elif t[0] in ('dictmod', 'dictsys', 'dictglobal') \
                        and expr.attr == 'get':
                    resultado.add(('get_dict',) + t)
            return resultado
        if isinstance(expr, ast.Subscript):
            resultado = set()
            clave = self.cadena(expr.slice)
            for t in self.tipos(expr.value):
                if t[0] in ('dictmod', 'dictsys', 'dictglobal'):
                    resultado |= self._tipo_clave_dict(t, clave)
                elif t == ('mod_dinamico',) and clave in \
                        LANZADORES + OS_LANZADORES:
                    resultado.add(('dinamico', 'dinamico'))
            return resultado
        if isinstance(expr, ast.Call):
            return self._tipos_llamada(expr)
        if isinstance(expr, ast.IfExp):
            return self.tipos(expr.body) | self.tipos(expr.orelse)
        if isinstance(expr, ast.BoolOp):
            resultado = set()
            for v in expr.values:
                resultado |= self.tipos(v)
            return resultado
        return set()

    def _tipos_llamada(self, nodo):
        resultado = set()
        for t in self.tipos(nodo.func):
            if t == ('cargador',) or t == ('cargador_dinamico',):
                arg = self._arg(nodo, 0, 'name')
                nombre = self.cadena(arg) if arg is not None else None
                if nombre in MODULOS:
                    resultado.add(('mod', MODULOS[nombre]))
                elif nombre is None:
                    resultado.add(('mod_dinamico',))
            elif t[0] == 'get_dict':
                clave = self.cadena(nodo.args[0]) if nodo.args else None
                resultado |= self._tipo_clave_dict(t[1:], clave)
            elif t[0] == 'attrgetter_de':
                if nodo.args:
                    for base in self.tipos(nodo.args[0]):
                        if base[0] == 'mod':
                            if t[1] is None and base[1] in ('subprocess', 'os'):
                                resultado.add(('dinamico', base[1]))
                            elif t[1] is not None:
                                resultado |= self._tipo_atributo_modulo(
                                    base[1], t[1])
                        elif base == ('mod_dinamico',) and t[1] in \
                                LANZADORES + OS_LANZADORES:
                            resultado.add(('dinamico', 'dinamico'))
            elif t == ('builtin', 'getattr'):
                objeto = self._arg(nodo, 0, 'object', 'obj')
                nombre_attr = self._arg(nodo, 1, 'name')
                if objeto is not None and nombre_attr is not None:
                    attr = self.cadena(nombre_attr)
                    for base in self.tipos(objeto):
                        if base[0] == 'mod':
                            if attr is None and base[1] in ('subprocess', 'os', 'asyncio', 'pty'):
                                resultado.add(('dinamico', base[1]))
                            elif attr is None and base[1] == 'importlib':
                                resultado.add(('cargador_dinamico',))
                            elif attr is None and base[1] == 'builtins':
                                resultado.add(('builtin_dinamico',))
                            elif attr is not None:
                                resultado |= self._tipo_atributo_modulo(
                                    base[1], attr)
                        elif base[0] == 'dictsys' and attr is not None:
                            resultado |= self._tipo_clave_dict(
                                ('dictsys',), attr)
                        elif base == ('mod_dinamico',):
                            # getattr(x, 'run') sí; getattr(x, nombre)
                            # no: vía inocua de dependencias opcionales.
                            if attr in LANZADORES + OS_LANZADORES \
                                    + ASYNCIO_LANZADORES:
                                resultado.add(('dinamico', 'dinamico'))
                            elif attr == 'import_module':
                                resultado.add(('cargador_dinamico',))
            elif t == ('builtin', 'vars'):
                if not nodo.args:
                    resultado.add(('dictglobal',))
                else:
                    for base in self.tipos(nodo.args[0]):
                        if base[0] == 'mod':
                            resultado.add(('dictmod', base[1]))
                        elif base == ('mod_dinamico',):
                            resultado.add(('dictmod', 'dinamico'))
            elif t in (('builtin', 'globals'), ('builtin', 'locals')):
                resultado.add(('dictglobal',))
            elif t == ('builtin', 'attrgetter'):
                attr = self.cadena(nodo.args[0]) if nodo.args else None
                resultado.add(('attrgetter_de', attr))
            elif t == ('builtin', 'methodcaller'):
                attr = self.cadena(nodo.args[0]) if nodo.args else None
                resultado.add(('methodcaller_de', attr))
            elif t == ('builtin', 'partial'):
                if nodo.args:
                    resultado.add(('parcial', nodo.args[0],
                                   tuple(nodo.args[1:]),
                                   tuple(nodo.keywords)))
            elif t[0] == 'parcial':
                sintetico = ast.Call(func=t[1],
                                     args=list(t[2]) + list(nodo.args),
                                     keywords=list(t[3])
                                     + list(nodo.keywords))
                resultado |= self.tipos(sintetico)
            elif t[0] == 'methodcaller_de':
                if nodo.args:
                    for base in self.tipos(nodo.args[0]):
                        if base[0] == 'mod':
                            if t[1] is None and base[1] in (
                                    'subprocess', 'os', 'asyncio', 'pty'):
                                resultado.add(('dinamico', base[1]))
                            elif t[1] is not None:
                                # el resultado es el del lanzamiento; se
                                # marca con el tipo del lanzador para que
                                # la revisión lo atrape en esta llamada
                                resultado |= self._tipo_atributo_modulo(
                                    base[1], t[1])
                        elif base == ('mod_dinamico',) and t[1] in \
                                LANZADORES + OS_LANZADORES:
                            resultado.add(('dinamico', 'dinamico'))
            elif t == ('builtin', 'compile'):
                arg = self._arg(nodo, 0, 'source')
                codigo = self.cadena(arg) if arg is not None else None
                resultado.add(('codigo', codigo))
        return resultado

    @staticmethod
    def _arg(nodo, indice, *nombres_kw):
        if len(nodo.args) > indice:
            return nodo.args[indice]
        for kw in nodo.keywords:
            if kw.arg in nombres_kw:
                return kw.value
        return None

    def _modulo_cargado(self, nodo):
        """Nombre de módulo si nodo es llamada a un cargador, '' si el
        nombre no es resoluble, None si no es llamada a cargador."""
        if not isinstance(nodo, ast.Call):
            return None
        if not (self.tipos(nodo.func)
                & {('cargador',), ('cargador_dinamico',)}):
            return None
        arg = self._arg(nodo, 0, 'name')
        return self.cadena(arg) or '' if arg is not None else ''

    # ---------- revisión ----------
    def revisar(self, tree):
        malos = list(self.malos)
        for nodo in ast.walk(tree):
            if isinstance(nodo, ast.Call):
                malos += self._revisar_llamada(nodo)
            if isinstance(nodo, (ast.Call, ast.Attribute, ast.Subscript)) \
                    or (isinstance(nodo, ast.Name)
                        and isinstance(nodo.ctx, ast.Load)):
                for t in self.tipos(nodo):
                    if t in (('lanz', 'subprocess'), ('lanz', 'os'),
                             ('lanz', 'asyncio'), ('lanz', 'pty')) \
                            or t[0] == 'dinamico':
                        malos.append(
                            f"{self.nombre}:{nodo.lineno} lanzamiento o "
                            "referencia a lanzador de subproceso fuera de "
                            f"core.proceso ({t[1]})")
                        break
            if isinstance(nodo, ast.Constant) \
                    and isinstance(nodo.value, str):
                malos += _violaciones_plantilla(
                    nodo.value, self.nombre, nodo.lineno)
        # sin duplicados, orden estable
        return list(dict.fromkeys(malos))

    def _codigo_de_eval(self, nodo):
        """(texto|None, verificable) del código de un eval/exec."""
        arg = self._arg(nodo, 0, 'source')
        if arg is None:
            return None, True
        texto = self.cadena(arg)
        if texto is not None:
            return texto, True
        if isinstance(arg, ast.Constant) \
                and isinstance(arg.value, (int, float, bool)):
            return None, True
        for t in self.tipos(arg):
            if t[0] == 'codigo':
                return t[1], t[1] is not None
        if isinstance(arg, ast.Call) \
                and ('builtin', 'compile') in self.tipos(arg.func):
            fuente = self._arg(arg, 0, 'source')
            texto = self.cadena(fuente) if fuente is not None else None
            return texto, texto is not None
        return None, False

    def _revisar_llamada(self, nodo):
        malos = []
        tipos_func = self.tipos(nodo.func)
        for t in tipos_func:
            if t[0] == 'parcial':
                sintetico = ast.Call(func=t[1],
                                     args=list(t[2]) + list(nodo.args),
                                     keywords=list(t[3])
                                     + list(nodo.keywords))
                ast.copy_location(sintetico, nodo)
                malos += self._revisar_llamada(sintetico)
        if isinstance(nodo.func, ast.Name) \
                and nodo.func.id in ('map', 'filter') \
                and nodo.func.id not in self.definidos \
                and len(nodo.args) >= 2:
            # map(eval, [codigo]) / map(getattr, [mod], ['run']) ejecutan
            # la función sobre cada elemento al consumirse. Con un
            # iterable no literal (map(eval, codigos)) el código no es
            # verificable estáticamente: se marca, igual que un
            # eval(codigo_externo).
            listas = [a.elts if isinstance(a, (ast.List, ast.Tuple)) else None
                      for a in nodo.args[1:]]
            tipos_aplicada = self.tipos(nodo.args[0])
            if tipos_aplicada & {('builtin', 'eval'), ('builtin', 'exec'),
                                 ('builtin', 'getattr')} \
                    and not all(l is not None for l in listas):
                malos.append(
                    f"{self.nombre}:{nodo.lineno} {nodo.func.id}() con "
                    "eval/exec/getattr sobre iterable no literal: código "
                    "no verificable estáticamente")
            if all(l is not None for l in listas):
                for elementos in zip(*listas):
                    sintetico = ast.Call(func=nodo.args[0],
                                         args=list(elementos), keywords=[])
                    ast.copy_location(sintetico, nodo)
                    malos += self._revisar_llamada(sintetico)
                    for t in self.tipos(sintetico):
                        if t in (('lanz', 'subprocess'), ('lanz', 'os'),
                                 ('lanz', 'asyncio'), ('lanz', 'pty')) \
                                or t[0] == 'dinamico':
                            malos.append(
                                f"{self.nombre}:{nodo.lineno} map() con "
                                "lanzador de subproceso fuera de "
                                "core.proceso")
                            break
        if ('lanz', 'helper') in tipos_func:
            if any(k.arg == 'creationflags' for k in nodo.keywords):
                malos.append(
                    f"{self.nombre}:{nodo.lineno} creationflags suelto; "
                    "usa flags_extra y el helper suma CREATE_NO_WINDOW")
            return malos
        if self._modulo_cargado(nodo) in ('subprocess', 'os'):
            malos.append(
                f"{self.nombre}:{nodo.lineno} importación dinámica de "
                "subprocess/os; usa core.proceso")
        if tipos_func & {('builtin', 'eval'), ('builtin', 'exec')}:
            texto, verificable = self._codigo_de_eval(nodo)
            if texto is not None:
                malos += [f"{self.nombre}:{nodo.lineno} eval/exec con "
                          f"código que lanza: {v}"
                          for v in _violaciones_codigo(texto)]
            elif not verificable:
                malos.append(
                    f"{self.nombre}:{nodo.lineno} eval/exec con código no "
                    "verificable estáticamente; no se puede probar seguro")
        if ('builtin_dinamico',) in tipos_func and nodo.args:
            texto = self.cadena(nodo.args[0])
            if texto is not None:
                malos += [f"{self.nombre}:{nodo.lineno} builtin dinámico "
                          f"con código que lanza: {v}"
                          for v in _violaciones_codigo(texto)]
        return malos


def violaciones_en_fuente(fuente, nombre='<snippet>'):
    """Devuelve lista de violaciones en un fragmento de código."""
    tree = ast.parse(fuente)
    return _Detector(tree, nombre).revisar(tree)


def _violaciones_codigo(texto):
    """Código que se va a ejecutar (eval/exec): cualquier lanzamiento
    fuera del helper cuenta, aunque lleve CREATE_NO_WINDOW."""
    try:
        return violaciones_en_fuente(textwrap.dedent(texto), '<eval>')
    except SyntaxError:
        return _violaciones_plantilla_texto(texto, '<eval>', 1)


_PATRON_PLANTILLA = re.compile(
    r'subprocess|__import__|import_module'
    r'|\bos\.(?:' + '|'.join(OS_LANZADORES) + r')\s*\('
    r'|\bimport\s+os\b|from\s+os\s+import'
    r'|getattr\s*\([^)]*[\'"](?:' + '|'.join(LANZADORES + OS_LANZADORES)
    + r')[\'"]'
    r'|vars\s*\([^)]*\)\s*\[')


def _contiene_create_no_window(expr):
    for nodo in ast.walk(expr):
        if isinstance(nodo, ast.Attribute) and nodo.attr == 'CREATE_NO_WINDOW':
            return True
        if isinstance(nodo, ast.Name) and nodo.id == 'CREATE_NO_WINDOW':
            return True
        if isinstance(nodo, ast.Constant) and nodo.value == 'CREATE_NO_WINDOW':
            return True
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, int) \
                and nodo.value & 0x08000000:
            return True
    return False


def _violaciones_plantilla(texto, nombre, linea):
    """Código generado en un string: CREATE_NO_WINDOW debe estar aplicado
    sintácticamente en el creationflags del lanzamiento."""
    if not _PATRON_PLANTILLA.search(texto):
        return []
    try:
        tree = ast.parse(textwrap.dedent(texto))
    except SyntaxError:
        return _violaciones_plantilla_texto(texto, nombre, linea)
    det = _Detector(tree, nombre)
    malos = []
    llamadas = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    hay_lanzamiento = False
    for nodo in llamadas:
        tipos_func = det.tipos(nodo.func)
        if ('lanz', 'subprocess') in tipos_func:
            hay_lanzamiento = True
            kw = next((k for k in nodo.keywords
                       if k.arg == 'creationflags'), None)
            if kw is None or not _contiene_create_no_window(kw.value):
                malos.append(
                    f"{nombre}:{linea} plantilla sin CREATE_NO_WINDOW "
                    "aplicado en creationflags del lanzamiento")
        elif tipos_func & {('lanz', 'os'), ('lanz', 'asyncio'),
                           ('lanz', 'pty')} \
                or any(t[0] == 'dinamico' for t in tipos_func):
            malos.append(f"{nombre}:{linea} plantilla lanza sin helper "
                         "(os/dinámico no admite CREATE_NO_WINDOW)")
        elif tipos_func & {('builtin', 'eval'), ('builtin', 'exec')}:
            codigo, verificable = det._codigo_de_eval(nodo)
            if codigo is not None:
                malos += [f"{nombre}:{linea} plantilla eval/exec con "
                          f"código que lanza: {v}"
                          for v in _violaciones_codigo(codigo)]
            elif not verificable:
                malos.append(f"{nombre}:{linea} plantilla eval/exec con "
                             "código no verificable estáticamente")
    if not malos and det.malos and not hay_lanzamiento:
        malos += [f"{nombre}:{linea} plantilla: {m}" for m in det.malos]
    return malos


def _segmentos_llamada(llamada):
    """Argumentos de una llamada en texto, separados por comas de nivel
    superior (respetando paréntesis/corchetes/llaves y comillas)."""
    inicio = llamada.find('(')
    if inicio < 0:
        return []
    interior = llamada[inicio + 1:]
    if interior.endswith(')'):
        interior = interior[:-1]
    segmentos, nivel, comilla, actual = [], 0, None, ''
    for c in interior:
        if comilla:
            actual += c
            if c == comilla:
                comilla = None
            continue
        if c in '\'"':
            comilla = c
        elif c in '([{':
            nivel += 1
        elif c in ')]}':
            nivel -= 1
        elif c == ',' and nivel == 0:
            segmentos.append(actual)
            actual = ''
            continue
        actual += c
    if actual.strip():
        segmentos.append(actual)
    return segmentos


def _violaciones_plantilla_texto(texto, nombre, linea):
    """Fallback si la plantilla no parsea: el creationflags con
    CREATE_NO_WINDOW debe estar dentro de los paréntesis del lanzamiento,
    en su propio argumento."""
    malos = []
    patron = re.compile(
        r'(?:subprocess|os)\.(?:' + '|'.join(LANZADORES + OS_LANZADORES)
        + r')\s*\('
        r'|\)\s*\.\s*(?:' + '|'.join(LANZADORES) + r')\s*\('
        r'|(?:getattr|vars)\s*\([^)]*(?:subprocess|os)[^)]*\)'
        r'\s*(?:\[[^\]]*\])?\s*\(')
    for m in patron.finditer(texto):
        nivel, i = 1, m.end()
        while i < len(texto) and nivel:
            nivel += {'(': 1, ')': -1}.get(texto[i], 0)
            i += 1
        llamada = texto[m.start():i]
        segmentos = _segmentos_llamada(llamada)
        if not any(re.match(r'\s*creationflags\s*=', s)
                   and 'CREATE_NO_WINDOW' in s for s in segmentos):
            malos.append(f"{nombre}:{linea} plantilla sin CREATE_NO_WINDOW "
                         "aplicado en creationflags del lanzamiento")
    return malos


def _archivos_produccion():
    for f in sorted(ROOT.rglob('*.py')):
        rel = f.relative_to(ROOT)
        if any(p in EXCLUIDAS for p in rel.parts):
            continue
        if rel == pathlib.Path('core/proceso.py'):
            continue  # único lanzador autorizado, no una exclusión ciega
        yield f


def test_todo_subproceso_por_helper_central():
    malos = []
    for f in _archivos_produccion():
        malos += violaciones_en_fuente(
            f.read_text(encoding='utf-8', errors='ignore'),
            str(f.relative_to(ROOT)))
    assert not malos, f"subprocesos fuera del helper central: {malos}"


def test_escaneo_cubre_todo_el_arbol():
    cubiertos = {str(f.relative_to(ROOT)) for f in _archivos_produccion()}
    for esperado in ('main.py', 'scripts/verificar_windows.py',
                     'tools/check_db.py', 'tools/instalar_modelo.py'):
        assert esperado in cubiertos, f"{esperado} fuera del escaneo"
    carpetas = {p.split('/')[0] for p in cubiertos}
    assert {'core', 'services', 'ui', 'scripts', 'tools'} <= carpetas


def test_detector_atrapa_sin_bandera():
    assert violaciones_en_fuente("import subprocess\nsubprocess.run(['x'])\n")


def test_detector_atrapa_creationflags_cero():
    assert violaciones_en_fuente(
        "import subprocess\nsubprocess.run(['x'], creationflags=0)\n")
    assert violaciones_en_fuente(
        "from core import proceso\nproceso.run(['x'], creationflags=0)\n")


def test_detector_atrapa_creationflags_suelto_aunque_sea_correcto():
    assert violaciones_en_fuente(
        "from core import proceso\n"
        "proceso.run(['x'], creationflags=0x08000000)\n")


def test_detector_acepta_helper_y_flags_extra():
    assert not violaciones_en_fuente(
        "from core import proceso\nproceso.run(['x'], timeout=5)\n"
        "proceso.Popen(['y'], flags_extra=0x8)\n")


def test_detector_acepta_constantes_y_excepciones():
    assert not violaciones_en_fuente(
        "import subprocess\n"
        "from core import proceso\n"
        "try:\n"
        "    proceso.run(['x'], stdout=subprocess.DEVNULL)\n"
        "except subprocess.TimeoutExpired:\n"
        "    pass\n")


def test_helper_suma_create_no_window():
    import sys
    from core.proceso import kwargs_sin_ventana, flags_sin_ventana
    kw = kwargs_sin_ventana({'timeout': 1, 'flags_extra': 0x8})
    assert kw['timeout'] == 1 and 'flags_extra' not in kw
    if sys.platform == 'win32':
        assert kw['creationflags'] & flags_sin_ventana()
        assert kw['creationflags'] & 0x8


def test_sin_rutas_del_autor_en_el_paquete():
    # Todas las entradas que viajan en el ZIP fuente: cualquier carpeta
    # y cualquier extensión (también nombres de archivo), no solo .py.
    # Exclusiones justificadas: dependencias vendidas y artefactos
    # generados (.venv, node_modules, __pycache__, dist, build,
    # capturas) no viajan en el ZIP fuente.
    patron = re.compile(r'Users\\{1,2}(?:mateo|Mateo)\b|/home/(?:mateo|hatch)\b')
    malos = []
    for f in sorted(ROOT.rglob('*')):
        rel = f.relative_to(ROOT)
        if any(p in EXCLUIDAS - {'tests'} for p in rel.parts):
            continue
        if patron.search(str(rel)):
            malos.append(str(rel))
            continue
        if f.is_file() and patron.search(
                f.read_bytes().decode('utf-8', errors='ignore')):
            malos.append(str(rel))
    assert not malos, f"rutas del autor en el paquete: {malos}"
