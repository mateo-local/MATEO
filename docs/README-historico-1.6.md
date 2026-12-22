# MATEO para Windows — Versión 1.6.18

## Actualización 1.6.18 — Accesos Win32 DELETE / FILE_SHARE_DELETE / WRITE_DAC, arreglo del enlace «Saltar por ahora» y script de verificación en Windows real

Tres hallazgos reales de la re-auditoría de 1.6.17, verificados de forma independiente contra el código real antes de empaquetar (probe propio del integrador de 13 comprobaciones con ganchos propios, distintos a los tests 1618, más auditoría manual de todos los llamadores de `delete_by_handle`, `open_delete`, `open_existing` y `set_security_info`), con la suite completa en verde (1849 passed, 10 skipped: 1838 de base + 11 tests nuevos) y autodiagnóstico 10/10. GUI real verificada bajo Xvfb por el integrador: el enlace «Saltar por ahora y elegir yo el modelo» navega a Modelos (clic medido en (634, 667)) con su toast, y la página Modelos renderiza con 23 modelos. Sin modelos ni runtimes descargados. Sin cambios de interfaz salvo el enlace, que ahora funciona. Novedades:

- **Accesos Win32 DELETE / FILE_SHARE_DELETE / WRITE_DAC**: `open_existing` abría con solo GENERIC_WRITE (sin DELETE ni WRITE_DAC) y los dos sitios que borran por identificador y aplican la DACL (`_copy_file_secure_win32` y `_preparar_temp_restauracion_win32`) usaban ese identificador: en Windows real el borrado fallaría con acceso denegado y el parcial quedaba en disco. Ahora ambos abren con GENERIC_WRITE | DELETE | WRITE_DAC y compartición READ | DELETE (`open_existing` acepta parámetro `access`). `open_delete` abría con solo FILE_SHARE_READ: ahora abre por defecto con READ | DELETE y sus 5 llamadores llevan ese share. El simulador modela las tres denegaciones. `delete_by_fd` NO se modela (decisión documentada: en Windows real el HANDLE CRT no lleva DELETE; modelarlo rompería tests H-10/H-08A y el código real no puede corregirlo).
- **Enlace «Saltar por ahora y elegir yo el modelo»**: `store.js` hacía `localStorage.setItem` antes del `set()` sin try/catch y en file:// sin almacenamiento local el clic quedaba muerto. Ahora el `set()` va primero y el `setItem` va con try/catch en `omitirOnboarding()` y `setTheme()` (sin persistencia, solo vale esta sesión). Test JS nuevo (3/3).
- **Script de verificación en Windows real**: `scripts/verificar_windows.py` (12 comprobaciones: 11 comprobables + 1 omitido; ver la sección de abajo). El integrador lo adaptó a las firmas finales 1.6.18: la prueba 4 usa `open_existing` con acceso explícito, hay una prueba nueva 5d con WRITE_DAC, y la 5a ya no afirma que GENERIC_WRITE incluya WRITE_DAC (no lo incluye).
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real. Límites honestos: en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto; ventana POSIX residual fstat→unlink (confirmada con probe: un intercambio exactamente ahí sí borra el sustituto; no cerrable sin unlink por descriptor y no se usa `/proc/self/fd`); ventana residual si el temporal se intercambia entre su preparación y el `replace` (se detecta y falla en cerrado, pero el destino ya contiene el sustituto); el propietario no se transfiere por falta de privilegios; solo se transfiere la DACL; `delete_by_fd` sin modelar y su divergencia (las limpiezas sin identidad por descriptor pueden fallar en Windows real y dejar residuo antes que borrar por ruta); la corrida del script Windows sigue pendiente en el PC de Mateo.

## Actualización 1.6.17 — Cierre de H-10, H-12, H-11 y REG-01 (limpieza Windows solo por identificador, lectura con FILE_WRITE_ATTRIBUTES)

Cuatro hallazgos reales de la re-auditoría de 1.6.16, verificados de forma independiente contra el código real antes de empaquetar (probe propio del integrador de 10 comprobaciones con ganchos distintos a los tests 1617), con la suite completa en verde (1838 passed, 10 skipped: 1803 de base + 35 tests nuevos + 2 de integración de atime ya no fallando; los 2 skips extra frente al 1840/8 esperado son 2 tests de `chown` que se saltan con TMPDIR en el disco del workspace y pasan con TMPDIR=/tmp) y autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.16» (capturas tomadas antes de la subida de versión), bienvenida, Modelos (23 modelos), Chat, Ajustes y Conversación renderizan. Sin modelos ni runtimes descargados. Sin cambios de interfaz. Novedades:

- **Limpieza del temporal fallido por identificador (H-10)**: `_write_temp_win32_con_identidad` ya no hace `os.unlink(temp)` a ciegas en su `except`: con identidad conocida reabre con `open_delete`, verifica el objeto abierto y solo entonces borra con `delete_by_handle`; sin identidad, por descriptor (`delete_by_fd`); si nada se puede, no se borra nada (fail-closed).
- **Sin fallback por ruta al aplicar la DACL (H-12)**: si `set_security_info` falla en `_preparar_temp_restauracion_win32` y el borrado por identificador también falla, ya no se intenta `temp.unlink` por ruta: el temporal queda como residuo y la restauración falla en cerrado.
- **Limpieza condicionada a la identidad en todas las rutas (H-11)**: ambas restauraciones Win32, las tres puertas de verificación (enlace ELOOP, reparse point ya abierto, validación fallida sobre creado), los temporales de `apply_changes` (Windows y POSIX) y `_create_temp_anchored` solo borran si el nombre sigue ocupado por el objeto original; un sustituto plantado ahí sobrevive.
- **Lectura segura con FILE_WRITE_ATTRIBUTES (REG-01)**: la lectura Win32 abre con GENERIC_READ | FILE_WRITE_ATTRIBUTES, así que `set_file_time` ya no falla con acceso denegado al restaurar el atime del origen; el simulador modela ese fallo sin el acceso.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real. Límites honestos: en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto; ventana POSIX residual fstat→unlink (confirmada con probe: un intercambio exactamente ahí sí borra el sustituto; no cerrable sin unlink por descriptor y no se usa `/proc/self/fd`); ventana residual si el temporal se intercambia entre su preparación y el `replace` (se detecta y falla en cerrado, pero el destino ya contiene el sustituto); el propietario no se transfiere por falta de privilegios; solo se transfiere la DACL.

### Verificación en Windows real: `scripts/verificar_windows.py`

Para probar en un Windows real las 4 operaciones Win32 que usa la limpieza segura (CreateFileW, SetFileTime, SetSecurityInfo y SetFileInformationByHandle), sin tocar nada del usuario:

1. Descomprime el zip de MATEO en una carpeta (por ejemplo el Escritorio).
2. Abre PowerShell o cmd **en esa carpeta** (donde están `main.py` y la carpeta `core`).
3. Corre (usa el Python del entorno virtual que crea `instalar.bat`):
   ```
   .venv\Scripts\python.exe scripts\verificar_windows.py
   ```
   Si todavía no existe la carpeta `.venv` (nunca se corrió `instalar.bat`), usa el Python del sistema (3.11 o superior, instalado con la casilla "Add python.exe to PATH"):
   ```
   python scripts\verificar_windows.py
   ```
4. Qué esperar: 12 comprobaciones y 1 caso omitido (11 comprobables + 1 omitido). Cada línea dice `[PASA]`, `[FALLA]` u `[OMITIDO]` con el código de error Win32 exacto cuando algo falla, y al final un `RESUMEN: X/11 pasaron`. El script solo crea y borra archivos dentro de su propio tempdir (`mateo-verificacion-…`), no pide permisos de administrador y borra su tempdir al final. Nota: la prueba 5a comprueba la excepción de propietario de Windows (aplicar la DACL del archivo propio con solo GENERIC_WRITE, sin WRITE_DAC); si falla en Windows real no es un fallo de MATEO — el código desde 1.6.18 ya no depende de esa excepción y pide WRITE_DAC explícito, que es lo que comprueba la prueba 5d.
5. Qué hacer con el resultado: copia toda la salida (o una captura de la ventana) y mándasela a El Chapo. Si algo dice `[FALLA]`, no borres nada: el código de error Win32 que muestra es justo el dato que hace falta para corregirlo.

Pendiente: la corrida real en Windows aún no se ha hecho; el script solo está verificado por código + simulación (sintaxis, salida limpia "solo Windows" en Linux y lógica del resumen con un backend falso).

## Actualización 1.6.16 — Cierre de H-09A, H-09B, H-08A residual, H-08 POSIX residual y REG-01 (identidad y DACL en la restauración Win32, limpieza sin ruta, atime preservado)

Cinco hallazgos reales de la re-auditoría de 1.6.15, verificados de forma independiente contra el código real antes de empaquetar (probe propio de 10 comprobaciones con mecanismos de inyección distintos a los tests 1616, más un probe standalone de la ventana residual fstat→unlink), con la suite completa en verde (1803 passed, 10 skipped: 1762 de base + 17 + 14 + 10 del integrador) y autodiagnóstico 10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.16», bienvenida, Modelos (23 modelos), Chat, Ajustes y Conversación renderizan. Sin modelos ni runtimes descargados. Sin cambios de interfaz. Novedades:

- **Identidad del temporal en la restauración Win32 (H-09A)**: la identidad del temporal se captura por descriptor antes de cerrarlo y se compara con la del identificador reabierto tras el reemplazo; un sustituto regular de un solo enlace ya no recibe tiempos ni se borra: la restauración falla en cerrado sin tocarlo. La misma comparación protege la aplicación de la DACL al temporal.
- **DACL del respaldo en la restauración (H-09B)**: la DACL del respaldo se lee por identificador antes de crear nada y se aplica al temporal antes del reemplazo: el restaurado lleva la DACL del respaldo, no la heredada. Solo se transfiere la DACL: el propietario no se transfiere por falta de privilegios de restauración / toma de posesión, y la SACL exige SeSecurityPrivilege. Cierra el hueco que el integrador de 1.6.15 dejó documentado como pendiente.
- **Limpieza del respaldo fallido por identificador (H-08A residual)**: la identidad del destino fallido se captura justo después de crearlo y la limpieza reabre con `open_delete`, verifica la identidad y solo entonces borra con `delete_by_handle`; si la captura falló, se borra por el descriptor (`delete_by_fd`, nueva primitiva) y si eso tampoco se puede, no se borra nada.
- **Borrado de rollback POSIX sin ventana lstat→borrado (queda ventana residual fstat→unlink) (H-08 POSIX residual)**: el nombre temporal se reserva atómicamente con `O_CREAT | O_EXCL` y la última verificación es por descriptor (`openat` + `fstat` con `O_NOFOLLOW`) justo antes del unlink. El integrador aplicó el mismo patrón a la rama POSIX de `_copy_file_secure`, que tenía el mismo `unlink` por ruta en su `except`: ahora la limpieza solo borra si el objeto en `dst` tiene la misma identidad, es regular y de un solo enlace.
- **Preservación del atime (REG-01)**: la lectura segura restaura el atime del origen al valor pre-lectura por descriptor tras leer; verificado con TMPDIR en /tmp (tmpfs) y en overlay.
- **Decisión documentada**: `apply_changes` paso 3 NO preserva la DACL del destino (el contenido nuevo no tiene DACL de respaldo que reproducir; hacerlo convertiría ACE heredadas en explícitas y rompería aplicaciones legítimas hoy). El rollback sí restaura el original con su DACL.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real. Límites honestos: en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto; ventana POSIX residual fstat→unlink (confirmada con probe: un intercambio exactamente ahí sí borra el sustituto; no cerrable sin unlink por descriptor y no se usa `/proc/self/fd`); ventana residual si el temporal se intercambia entre su preparación y el `replace` (se detecta y falla en cerrado, pero el destino ya contiene el sustituto); el propietario no se transfiere por falta de privilegios.

## Actualización 1.6.15 — Cierre de H-08A, H-08B y H-08 resto (identidad y DACL en la copia Win32, borrado en rollback sin ventana lstat→borrado)

Cuatro arreglos de la 1.6.14, verificados de forma independiente contra el
código real antes de empaquetar (probe propio de 17 comprobaciones,
además de los 16 tests nuevos), con la suite completa en verde (1762
passed, 10 skipped: 1746 de base + 16 tests nuevos) y autodiagnóstico
10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.14»
(capturas tomadas antes de la subida de versión), bienvenida, Modelos
(23 modelos), Chat, Conversación y Ajustes renderizan. Sin modelos ni
runtimes descargados. Sin cambios de interfaz. Novedades:

- **Identidad del respaldo en la copia Win32 (H-08A)**: `_copy_file_secure_win32` captura la identidad del objeto creado antes de cerrar el descriptor (`get_file_info_by_fd`) y la compara con la del identificador reabierto; un sustituto regular de un solo enlace ya no recibe tiempos ni se borra: el respaldo falla en cerrado sin tocarlo.
- **DACL del origen al respaldo (H-08B)**: nuevas primitivas `get_security_info` / `set_security_info` / `free_security_descriptor` (advapi32, solo DACL); la DACL del origen se lee por identificador antes de crear el destino y se aplica al destino verificado antes de fijar los tiempos. Solo se transfiere la DACL: el propietario no se transfiere por falta de privilegios de restauración / toma de posesión, y la SACL exige SeSecurityPrivilege.
- **Borrado en rollback sin ventana lstat→borrado (queda ventana residual fstat→unlink) (H-08 resto)**: en Windows la identidad del objeto abierto se compara con la del `lstat` previo y un intercambio se aborta en cerrado; en POSIX el objeto se renombra a un nombre único aleatorio bajo el mismo `dir_fd`, se verifica su identidad (st_dev, st_ino) y solo entonces se borra por ese nombre único (segunda verificación justo antes del unlink); si la verificación falla, el objeto se devuelve a su sitio.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real. Límites honestos: en FAT/exFAT el borrado Windows no compara identidad (índice 0) y la ventana lstat→apertura persiste, acotada al proyecto; ventana POSIX residual de microsegundos entre la última verificación y el unlink del nombre único (el unlink nunca sigue enlaces y el daño no sale del directorio); la DACL solo se transfiere en `_copy_file_secure_win32` y no en `_write_temp_win32` / `_restore_file_secure_win32`; el propietario no se transfiere por falta de privilegios.
- **Pendiente — hueco verificado por el integrador (no es alcance de H-08, hallazgo nuevo probable en la próxima auditoría)**: `_restore_file_secure_win32` no compara la identidad del objeto reabierto con la del temporal sustituido ni transfiere la DACL del respaldo (el restaurado lleva la DACL heredada del padre). Demostrado con probe propio: un sustituto regular de un solo enlace intercambiado entre el reemplazo y la reapertura recibe el mtime del respaldo y la restauración termina en éxito; el daño es solo de metadatos (el contenido no se escribe a través del sustituto). Queda documentado para una revisión posterior, sin tocar la restauración en esta pasada por riesgo de regresión.

## Actualización 1.6.14 — Cierre de H-06, H-07 y H-08, H-03A identidad y borrado por identificador en rollback

Cinco arreglos de la 1.6.13, verificados de forma independiente contra el
código real antes de empaquetar, con la suite completa en verde (1746
passed, 10 skipped: 1722 de base + 24 tests nuevos) y autodiagnóstico
10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.14»,
Modelos, Chat, Papelera y Ajustes renderizan. Sin modelos ni runtimes
descargados. Sin cambios de interfaz. Novedades:

- **Hardlinks en el snapshot (H-06)**: la restauración Win32 ya no fija tiempos sobre un hardlink intercambiado entre el reemplazo y la apertura: se comprueba `number_of_links == 1` antes del reemplazo y otra vez antes de SetFileTime; en POSIX se rechaza un destino regular con más de un enlace antes de crear el temporal.
- **Preservación del atime (H-07)**: los lectores seguros devuelven la meta pre-lectura (atime/mtime capturados del descriptor antes de leer); el contenido se verifica por descriptor antes de fijar tiempos y ya no se relee el destino tras el renombrado ni el respaldo en el paso 1 de `apply_changes`.
- **Copia compatible con Windows (H-08)**: `_copy_file_secure` tiene rama Windows con solo primitivas existentes (modo en la creación, verificación por descriptor, `set_file_time` por identificador; si falla, el destino se borra por identificador). Antes rompía `apply_changes` en Windows real para cualquier archivo modificado.
- **Identidad de la raíz (H-03A)**: el pin Win32 compara la identidad (volumen + índice) capturada antes del pin con la del identificador fijado, además de la comparación de cadenas; en POSIX se compara `(st_dev, st_ino)` del fd raíz.
- **Borrado por identificador en rollback (residual)**: los archivos creados ya no se borran con `unlink()` por ruta: padre anclado por descriptor en POSIX y borrado por identificador (`open_delete` + `delete_by_handle`) en Windows.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real, ni la liberación del dispositivo por el driver sin micrófono real. Límites honestos: queda la ventana lstat→unlink en POSIX (documentada: `unlink` nunca sigue enlaces); una raíz envenenada ANTES de la llamada no se detecta en `restore_snapshot`; un archivo legítimo del proyecto con más de un enlace ya no se restaura por el camino de rollback (falla en cerrado, restauración manual desde el snapshot).

## Actualización 1.6.13 — Cierre de H-03A (resto), H-04 y H-05: restauración sin truncado ni metadatos por ruta

Tres arreglos de la 1.6.12, verificados de forma independiente contra el
código real antes de empaquetar, con la suite completa en verde (1722
passed, 10 skipped: 1703 de base + 19 tests nuevos) y autodiagnóstico
10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.13»,
Modelos y Ajustes renderizan sin tracebacks. Sin modelos ni runtimes
descargados. Sin cambios de interfaz. Novedades:

- **La raíz fijada tiene que coincidir con la raíz resuelta antes del pin (H-03A resto)**: un ancestro sustituido por un enlace/junction entre la resolución y el pin ya no fija un directorio fuera del proyecto: el chequeo nuevo rechaza con OSError sin escribir nada.
- **La restauración ya no trunca el destino ni escribe a través de un hardlink (H-04)**: sin `O_TRUNC` en el módulo; temporal + reemplazo atómico en ambas ramas; un destino con más de un enlace se rechaza antes de sustituirlo.
- **Modo y marcas de tiempo por descriptor, nunca por ruta (H-05)**: `_copy_file_secure` y los temporales fijan modo y tiempos con `os.fchmod` / `os.utime(fd)` antes de cerrar; no queda `os.chmod` por ruta en el módulo.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un Windows real. Tampoco se probaron las ramas Windows reales (solo código + simulación), ni el micrófono físico en Windows real. Límites honestos: una raíz envenenada ANTES de la llamada no se detecta en `restore_snapshot`; un archivo legítimo del proyecto con más de un enlace ya no se restaura por el camino de rollback (falla en cerrado, restauración manual desde el snapshot).

## Actualización 1.6.12 — Cierre de H-03 (resto): restauración anclada sin CREATE_ALWAYS y con raíz fijada

Un solo arreglo de la 1.6.11, verificado de forma independiente contra el
código real antes de empaquetar, con la suite completa en verde (1703
passed, 10 skipped: 1684 de base + 19 tests nuevos) y autodiagnóstico
10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.12»,
Modelos y Ajustes renderizan sin tracebacks. Sin modelos ni runtimes
descargados. Sin cambios de interfaz. Novedades:

- **Restauración anclada en Windows, sin CREATE_ALWAYS**: el destino
  existente se abre con OPEN_EXISTING (sin truncar ni crear), se
  verifica el objeto abierto (ni enlace ni directorio, ruta final
  dentro de la raíz fijada) y solo entonces se trunca por identificador
  y se escribe. Si no existe, se crea con CREATE_NEW y el reintento
  acotado a 3 intentos. La raíz del proyecto también se fija con un
  identificador abierto, así que ya no puede sustituirse por un junction
  antes de la apertura.
- **Marcas de tiempo por identificador**: `SetFileTime` por handle
  después de escribir y antes de cerrar (Windows); en la rama POSIX,
  modo y tiempos por descriptor (`os.fchmod` + `os.utime(fd)`). Ya no
  hay `os.utime` por ruta en el camino de restauración.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron las ramas Windows reales (solo
  código + simulación), ni el micrófono físico en Windows real.

## Actualización 1.6.11 — Cierre de los 3 hallazgos restantes de la re-auditoría de la 1.6.10 (H-01 resto, H-02 máximo / H-04, H-03)

Tres arreglos de la 1.6.10, verificados de forma independiente contra el
código real antes de empaquetar, con la suite completa en verde (1684
passed, 10 skipped: 1653 de base + 31 tests nuevos) y autodiagnóstico
10/10. GUI real verificada bajo Xvfb: título «MATEO Studio 1.6.11»,
Modelos y Ajustes renderizan sin tracebacks. Sin modelos ni runtimes
descargados. Sin cambios de interfaz. Novedades:

- **Micrófono: cierre defensivo también en fallos ordinarios de
  `start()`/`stop()`**: una excepción ordinaria (no timeout) ya no
  suelta el grabador sin cerrarlo: la conversación por voz y el
  dictado ejecutan el cierre defensivo inmediato y bloquean la
  siguiente sesión hasta reiniciar si no se confirma. Si `start()`
  devuelve None o falla con la fuente ya creada, la fuente se destruye
  con confirmación antes de re-lanzar el error. El dictado ya no marca
  el gate si el constructor del grabador falla (sin micrófono). El
  comportamiento de timeouts no cambia. Límite honesto: `destroyed`
  confirma que el objeto quedó destruido, que es lo que libera el
  dispositivo en Qt; la liberación del dispositivo físico por el driver
  en Windows real no se ha comprobado sin micrófono físico, y los
  tests usan QObjects reales en miniatura, no un `QAudioSource` real.
- **Bot: tope de usuarios acotado a 10000 por las tres vías**: un valor
  mayor queda en 10000 por constructor, variable de entorno y
  `settings.json` (antes solo `settings.json` acotaba); 0 o negativo
  sigue volviendo al defecto seguro 500. El modo privado sigue
  desactivado por defecto.
- **Restauración anclada en Windows**: `_restore_file_secure` ya no
  sigue enlaces en Windows (`_O_NOFOLLOW` vale 0 ahí): abre con
  CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT, verifica el objeto
  abierto y fija la cadena de padres antes de escribir; la rama POSIX
  queda intacta. Verificado por código + simulación, no en un Windows
  real.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron las ramas Windows reales (solo
  código + simulación).

## Actualización 1.6.10 — Fusión y verificación de los 2 agentes de arreglo (H-01 micrófono, H-02 tope del bot)

Dos arreglos de la 1.6.9, verificados de forma independiente antes de
empaquetar, con la suite completa en verde (1653 passed, 10 skipped:
1632 de base + 21 tests nuevos) y autodiagnóstico 10/10. Sin modelos
ni runtimes descargados. Sin cambios de interfaz. Novedades:

- **Micrófono con hilo propietario**: cada `VoiceRecorder` crea su
  propio hilo Qt con bucle de eventos y toda la vida del
  `QAudioSource` (crear, parar, destruir) se ordena a ese hilo;
  `close()` destruye en el hilo propietario y la señal `destroyed`
  lo confirma. Si el cierre no se confirma, la sesión de voz se para
  con un error fatal explícito y no se arranca otra hasta reiniciar
  la app; el mismo gate aplica al dictado. Un doble `cancel()`
  defensivo ya no puede blanquear un cierre sin confirmar. Límite
  honesto: `destroyed` confirma que el objeto quedó destruido, que
  es lo que libera el dispositivo en Qt; la liberación del
  dispositivo físico por el driver en Windows real no se ha
  comprobado sin micrófono físico aquí.
- **Tope del bot sin desactivación**: `max_users=0` o negativo vuelve
  al defecto seguro 500 por constructor, variable de entorno y
  `settings.json`; con 600 usuarios distintos la tabla se queda en
  500 (expulsión LRU) y la memoria no crece sin freno.

## Actualización 1.6.9 — Fusión de los 3 agentes de la re-auditoría de la 1.6.8

Los 6 hallazgos de la re-auditoría de la 1.6.8 se repartieron entre 3
agentes en paralelo sobre áreas disjuntas y se fusionaron aquí, con la
suite completa en verde (1629 passed, 10 skipped: 1543 de base + 86
tests nuevos) y autodiagnóstico 10/10. Sin modelos ni runtimes
descargados en la fusión. Sin cambios de interfaz. Novedades:

- **Registro con apertura segura en Windows**: `_leer_registro_seguro()`
  despacha a una rama Windows con CreateFileW + FILE_FLAG_OPEN_REPARSE_POINT
  (solo FILE_SHARE_READ), rechazo de reparse points, ruta final dentro del
  directorio del registro y DACL efectiva sobre el identificador abierto
  (GetSecurityInfo); en POSIX sigue O_NOFOLLOW. La rama Windows está
  verificada por código + simulación (`_FakeWin32`), no en un Windows real.
- **Cierre efectivo del micrófono**: `VoiceRecorder.close()` ya no usa
  `deleteLater()` como prueba — los experimentos con Qt real demostraron
  que, con el borrado diferido pendiente, soltar la referencia NO destruye
  el objeto y `processEvents()` no entrega el borrado; solo un `QEventLoop`
  en el hilo propietario lo hace, y la destrucción por soltar la referencia
  solo funciona desde el hilo propietario. `close()` destruye soltando la
  referencia y lo confirma con la señal `destroyed`, con detección de hilo
  distinto. `_liberar_grabador()` devuelve bool y registra advertencia si
  no se confirma. El flujo de dictado (`ui/webstudio.py`) ahora también
  llama a `close()` al parar y al fallar `start()`.
- **Piper con transacción completa**: el movimiento del directorio anterior
  y el cálculo del manifiesto ya están dentro del `try` protegido; si el
  manifiesto falla tras el movimiento, entra el rollback verificado.
- **Bot con tope de usuarios**: `_RateLimiter` tiene un máximo de 500
  registros (configurable por constructor, `BOT_RATE_LIMIT_MAX_USERS` y
  `settings.json`, 0 = sin tope) con expulsión LRU segura: nunca se expulsa
  un registro bloqueado ni uno sin cuota. El modo privado sigue desactivado
  por defecto, por decisión de Mateo.
- **ZIP con presupuesto compartido**: `ExtractionBudget` (3 GiB por
  instalación) se comparte entre todos los ZIP de `install_runtime()`; el
  tope por ZIP sigue siendo 2 GiB / 5000 entradas. Dimensionado: una
  instalación CUDA real suma ~1,1–1,5 GB; 3 GiB deja ~2x de margen.
- **Atajo con sintaxis estricta**: `parse_combination()` rechaza
  separadores consecutivos/sobrantes y modificadores repetidos antes de
  normalizar (`ctrl++alt+m`, `ctrl+ctrl+alt+m`).
- **Pendiente (cierre en el flujo normal de voz)**: en la conversación por
  voz la fuente se crea en el hilo `work` de `_run_with_timeout` y
  `close()` corre en el hilo del ciclo, así que ese cierre no se puede
  confirmar y queda la advertencia en el log cada turno; la confirmación
  sí funciona en el camino defensivo del `start()` con timeout (mismo
  hilo `work`) y en el dictado (hilo principal de Qt). El marshalling
  señal/slot Qt del ciclo sigue sin implementarse a propósito (el hilo del
  ciclo es un `threading.Thread` plano sin `QEventLoop`).
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron las ramas Windows reales (solo
  código + simulación).

## Actualización 1.6.8 — Fusión de los 4 agentes de la re-auditoría de la 1.6.7

Los hallazgos de la re-auditoría de la 1.6.7 se repartieron entre 4
agentes en paralelo sobre áreas disjuntas y se fusionaron aquí, con la
suite completa en verde (1543 passed, 10 skipped: 1454 de base + 89
tests nuevos) y autodiagnóstico 10/10. Sin modelos ni runtimes
descargados en la fusión. Sin cambios de interfaz. Novedades:

- **Voz con cierre verificable (micrófono)**: `VoiceRecorder.close()`
  nuevo; `start()` exige que el grabador esté cerrado y detenido
  antes de reabrir, y la conversación por voz solo da por cerrado el
  turno si `close()` lo confirma. El registro de instalación se lee
  comprobando la ACL antes de abrir, por bloques con tope de 1 MB y
  `O_NOFOLLOW`.
- **Piper con rollback verificado**: la restauración del directorio
  Piper se comprueba con manifiesto de hashes
  (`RollbackParcialError`); las descargas de Piper y del bot usan
  `stream=True` con cierre garantizado.
- **Bot con límite por usuario**: 30 respuestas por usuario cada 600
  s, con espera que se duplica hasta 600 s; configurable por
  constructor, variable de entorno y `settings.json` (claves
  `bot_rate_limit_*`, ya conservadas por `core/config.py`). El modo
  privado sigue desactivado por defecto, por decisión de Mateo.
- **ZIP de runtime con topes**: `_safe_extract` rechaza paquetes con
  más de 2 GiB descomprimidos o más de 5000 entradas, valida todo
  antes de extraer y verifica los bytes reales escritos.
- **Investigación con marcadores sanitizados**: una fuente maliciosa ya
  no puede fabricar un cierre falso del bloque de fuentes; el mensaje
  de sistema refuerza que las fuentes son datos no confiables.
- **Atajo y TOCTOU anclados**: la combinación se valida completa antes
  de `RegisterHotKey`; `apply_changes()` y `restore_snapshot()` usan
  operaciones ancladas a descriptores en POSIX y pin de la cadena de
  padres en Windows.
- **Pendiente (marshalling Qt)**: el ciclo de voz NO ordena
  `start()`/`stop()` al hilo propietario con señales y slots: su hilo
  es un `threading.Thread` plano sin bucle de eventos Qt y hacerlo
  exigiría reestructurarlo sobre `QEventLoop`. No es verificable en
  Linux sin Qt ni micrófono real; queda como trabajo pendiente, no se
  intentó a ciegas.
- **Riesgo residual (TOCTOU, Windows)**: en POSIX la ventana de la
  cadena de padres está cerrada; en Windows descansa en la semántica
  de compartición de `CreateFileW`, verificada por código + simulación,
  no en un Windows real. La restauración por descriptor en Windows
  conserva la ventana del componente final (ver el comentario de riesgo
  residual en `core/project_tools.py`).
- **Limitación residual (fuentes no confiables)**: sanitizar los
  marcadores no es una frontera de seguridad, es la mitigación que
  corresponde mientras el informe se arme desde una cadena: las
  fuentes siguen delimitadas como no confiables y el sistema prohíbe
  obedecerlas.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones
  manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin
  hacerse en un Windows real. Tampoco se probaron las ramas Windows
  reales (solo código + simulación).

## Actualización 1.6.7 — Cierre de los 14 hallazgos de la auditoría de la 1.6.6

Los 14 hallazgos de la auditoría externa (ChatGPT) de la 1.6.6 se
repartieron entre 4 agentes en paralelo y se fusionaron aquí, con la
suite completa en verde y autodiagnóstico 10/10. Sin modelos ni
runtimes descargados en la fusión. Los cuatro trabajos tocaron
archivos distintos de producción y no hubo conflictos. Novedades de
la fusión:

- **Registro de voz con candado (A-01)**: la escritura del registro de
  instalación espera hasta 5 s con backoff si otro proceso lo está
  escribiendo y cancela sin escribir (`RegistroBloqueoError`) si no
  consigue el candado; probado con 8 procesos reales.
- **ACE en Windows (A-02)**: la auditoría de la DACL respeta el orden:
  una denegación solo neutraliza las concesiones posteriores a ella,
  no las anteriores.
- **Registro re-verificado en cada lectura (A-03)**: en Windows se
  relee la DACL real del archivo de registro y de su directorio en
  cada lectura, no solo al guardar.
- **Temporales de proyecto (A-04)**: `_verify_parent_chain` comprueba
  cada directorio padre antes de crear un temporal y antes de cada
  reemplazo; el rollback no escribe a través de padres cambiados.
- **Whisper completo (A-05/A-06)**: se instala el ZIP completo con sus
  DLL (registradas como `whisper-dll:<ruta>`) y el rollback es
  verificado (`RollbackParcialError`, respaldos conservados).
- **Piper atómico (A-07)**: `_atomic_replace_files` con respaldos
  únicos (`mkstemp`) y restauración verificada.
- **Voz por voz (A-08)**: cierre defensivo del micrófono tras timeout
  (flag `_mic_sin_cerrar`).
- **Whisper sin digest (A-09)**: ver la nota honesta (S-02) más abajo.
- **Respuestas externas (A-11)**: `leer_json` con tope duro por
  bloques en `core/respuestas_externas.py`; también se aplica a las
  lecturas de releases de GitHub de Whisper y Piper.
- **Fuentes no confiables (A-12)**: las fuentes de investigación se
  delimitan como no confiables y el system prohíbe obedecerlas.
- **Atajo global (A-13)**: `UnregisterHotKey` con retorno comprobado y
  `unregister_error` visible.
- **Adjuntos (A-14)**: la lectura de texto plano se limita por bytes
  desde el descriptor abierto, sin fiarse del `stat()` previo.
- **Lectura segura (TOCTOU)**: en Windows la lectura abre solo con
  `FILE_SHARE_READ` y comprueba la clave de estabilidad
  (tamaño/mtime) antes y después de leer.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones
  manuales de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin
  hacerse en un Windows real. Tampoco se probaron las ramas Windows
  reales (solo código + simulación).
- **TOCTOU cerrado en 1.6.8 (con riesgo residual en Windows)**:
  `restore_snapshot()` ya no tiene la ventana que se documentó como
  pendiente en 1.6.7: usa operaciones ancladas en POSIX y pin de la
  cadena de padres en Windows. Queda el riesgo residual documentado en
  la sección 1.6.8 (la rama Windows está verificada por código +
  simulación, no en un Windows real).

## Actualización 1.6.6 — Cierre de los 5 hallazgos de la re-auditoría de la 1.6.5

Los 5 hallazgos de la re-auditoría de la 1.6.5 están cerrados
(registro de instalación atómico y con ACL restrictiva en Windows,
auditoría conservadora de las ACE de la DACL, lectura segura Win32
contra TOCTOU de enlaces, e instalación atómica de Whisper). Novedades
de la fusión:

- **Registro de voz/Piper (1)**: la escritura del registro de
  instalación ahora es atómica (temporal único con `mkstemp`, lock en
  proceso + lock de archivo, reemplazo atómico) y en Windows su ACL se
  restringe a usuario actual, SYSTEM y Administradores; si la ACL no
  se puede aplicar, el registro queda marcado como no protegido, nunca
  se finge protegido. El `checksum` cubre también ese flag.
- **ACE en Windows (2)**: `_windows_path_secure` enumera la DACL y
  rechaza cualquier permiso de escritura a un principal fuera de la
  allowlist, incluidas denegaciones entre SIDs distintos y ACE de
  objeto (fail-closed). La rama Windows real no se probó en Windows
  (solo código + simulación).
- **TOCTOU en Windows (3)**: la lectura segura abre con
  `FILE_FLAG_OPEN_REPARSE_POINT`, rechaza reparse points y verifica
  la identidad del archivo (volumen + índice) antes y después de
  leer. En Windows vale 0 el O_NOFOLLOW, así que esta rama Win32 lo
  sustituye. Tampoco se probó en Windows real (solo código +
  simulación con `_FakeWin32`).
- **Whisper atómico (4)**: la instalación del binario de voz prepara
  exe + `.sha256` en staging y los instala con reemplazo atómico y
  rollback si algo falla.
- **El registro no es una firma (5)**: el registro detecta cambios
  posteriores, no es una firma del fabricante: un atacante con los
  mismos permisos que el usuario puede reescribirlo (ver
  `services/voice.py`). La ACL restrictiva sube el listón, no lo
  convierte en firma.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron la rama Windows de AccessCheck,
  la auditoría de ACE ni la lectura segura Win32 en Windows real.

## Actualización 1.6.5 — Cierre de los 5 hallazgos de la re-auditoría de la 1.6.4

Los 5 hallazgos de la re-auditoría de la 1.6.4 están cerrados
(AccessCheck con el contrato real y allowlist de propietarios,
temporales y rollback seguros en las herramientas de proyecto, límites
DOCX/XLSX durante la lectura, registro de instalación con SHA-256 real
para Piper/voz, y tope de 1 MB en la búsqueda web). Novedades de la
fusión:

- **Seguridad / Windows (A)**: AccessCheck lee la denegación de
  `status.value`, WRITE_DAC se evalúa siempre y hay allowlist de
  propietarios (usuario actual, SYSTEM, Administradores,
  TrustedInstaller). La rama Windows real no se probó en Windows (solo
  código + simulación).
- **Herramientas de proyecto (B)**: temporales con `mkstemp` O_EXCL,
  duplicados rechazados antes del plan y rollback que limpia los
  directorios creados.
- **Adjuntos (C)**: los límites DOCX/XLSX actúan durante la lectura
  (topes de hojas, filas, columnas y párrafos) y el contexto se amplía
  en el hilo de generación.
- **Piper / voz (D)**: registro de instalación con SHA-256 real y
  detección de cambios por componente, visible en Ajustes con
  insignias propias («Sin cambios» / «¡Cambió!» / «Sin registro»).
  El registro detecta cambios posteriores, no es una firma del
  fabricante: un atacante con los mismos permisos que el usuario puede
  reescribirlo (ver `services/voice.py`).
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron la rama Windows de AccessCheck ni
  el spawn de Windows del hijo PDF en Windows real.

## Actualización 1.6.4 — Re-auditoría externa de la 1.6.3 (5 hallazgos)

Re-auditoría externa de la 1.6.3: los 5 hallazgos eran reales y están
arreglados (AccessCheck con token restringido en Windows y cierre de la
escritura de grupo en POSIX, contención de rutas y aplicación
transaccional en las herramientas de proyecto, audio WAV por streaming,
e integridad SHA-256 real por componente de Piper visible en Ajustes).
Novedades de la fusión:

- **Seguridad / Windows + POSIX (P1, ALTA)**: `_windows_path_secure`
  evalúa la DACL con AccessCheck sobre un token restringido, derecho por
  derecho, fail-closed; la escritura de grupo POSIX ya no se acepta a
  ciegas. La rama Windows real no se probó en Windows (solo código +
  simulación): quedan 3 validaciones prioritarias para el Windows de
  Mateo.
- **Herramientas de proyecto (P2, ALTA + P3, MEDIA)**: `scan()` /
  `relevant()` exigen contención en la raíz y `apply_changes()` es
  transaccional en 4 fases con rollback verificado. Si la lista trae la
  misma ruta dos veces, la operación falla atómicamente y revierte todo.
- **Audio por streaming (P4, MEDIA)**: el WAV se convierte por bloques
  (salida idéntica byte a byte, ~29× menos memoria: 321 KiB frente a
  ~9.269 KiB). OGG/M4A/FLAC/Opus siguen por ffmpeg y el MP3 se pasa tal
  cual a Whisper.
- **Piper en Ajustes (P5, MEDIA)**: `piper_status()` comprueba el
  SHA-256 real por componente (Motor y Voz por separado); sin hashes
  inventados, hoy sigue «Sin verificar». Insignias verificadas en la
  GUI real bajo Xvfb.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron la rama Windows de P1 ni el spawn
  de Windows del hijo PDF en Windows real.

## Actualización 1.6.3 — Re-auditoría externa de la 1.6.2 (4 hallazgos)

Re-auditoría externa de la 1.6.2: los 4 hallazgos eran reales y están
arreglados (permisos efectivos de las raíces de ejecutables y más
bloqueos de git, PDF en proceso hijo con límite real, remuestreo de
audio por bloques, e integridad SHA-256 de Piper visible en Ajustes).
Novedades de la fusión:

- **Raíces de ejecutables con permisos efectivos (H8)**: en POSIX el
  propietario debe ser root o el usuario y nadie más puede escribir; en
  Windows se recorre la DACL (sin probar en Windows real). Git bloquea
  `--stdin`, `-P`, las opciones exactas de `GIT_FORBIDDEN_LONG_EXACT` y
  valida `-L`.
- **PDF en proceso hijo (H9)**: fork en POSIX, spawn en Windows, con
  timeout real, terminate/kill y recogida siempre; `freeze_support()` en
  `main.py` para la build congelada de Windows.
- **Audio por bloques (H10)**: `_remuestrear_a_16k()` produce por
  bloques de 4096 muestras (pico 755 KiB frente a 3.712 KiB, misma
  salida bit a bit). El streaming extremo a extremo queda pendiente: la
  firma actual sigue recibiendo y devolviendo el `array` completo.
- **Piper en Ajustes (H11)**: fila «Integridad SHA-256» con Motor y Voz
  por separado (`verified`/`partial`/`unverified`).
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales
  de `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en
  un Windows real. Tampoco se probaron la rama Windows de H8 ni el spawn
  de Windows del hijo PDF en Windows real.

## Actualización 1.6.2 — Re-auditoría externa de la 1.6.1 (9 hallazgos)

Re-auditoría externa de la 1.6.1: cada hallazgo se revisó contra el código
real. Los reales están arreglados (resolución de ejecutables solo en
ubicaciones confiables, `git diff --no-index` bloqueado, anti-SSRF en las
dos rutas de `requests`, topes de PDF y WAV, rollback e integridad de
Piper, aviso y modo privado del bot); Whisper no necesitó cambios (el
digest ya se exige cuando GitHub lo publica). Novedades de la fusión:

- **Resolución segura de ejecutables (S-01)**: se recorre todo el PATH y
  solo vale un ejecutable cuya ruta resuelta viva bajo una raíz confiable
  (en Windows: `%SystemRoot%`, `%ProgramFiles%`, `%ProgramData%`,
  `%LOCALAPPDATA%\Programs` y `WindowsApps`); nunca `.bat`/`.cmd`.
- **Git sin escapes (N-01)**: `git diff --no-index` bloqueado, y toda ruta
  que git pueda interpretar se valida dentro del proyecto.
- **Anti-SSRF en las dos rutas de `requests` (V-05, N-07)**: mínimo
  `requests>=2.32`; la ruta 2.31 queda cubierta como red de seguridad, y la
  sesión segura no lee proxies del entorno (`trust_env=False`).
- **Adjuntos con topes reales (N-02, N-03)**: PDF con tope de 200 páginas,
  corte temprano y 30 s de presupuesto; WAV por bloques en `array('f')`,
  con topes de 600 s y 30 millones de muestras.
- **Piper transaccional de verdad (N-04, N-05)**: el rollback borra los
  archivos nuevos del primer uso, los `.sha256` entran en la transacción y
  la integridad se informa por componente.
- **Bot: aviso de modo público y tarjeta en Ajustes (N-06)**: Ajustes →
  Bot trae el interruptor «Modo privado», los IDs autorizados y el aviso
  rojo en modo público (el bot sigue público por defecto por decisión del
  proyecto).
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de
  `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un
  Windows real. Tampoco se probó con Requests 2.31 instalada ni las raíces
  Windows de S-01 en Windows real.

## Actualización 1.6.1 — Corrección única de la auditoría externa de la 1.6.0 (23 hallazgos)

Auditoría externa de la 1.6.0: cada hallazgo se revisó contra el código real.
Los reales están arreglados (seguridad del instalador y del runtime, Piper y
bot, anti-SSRF, exportación, Developer); los descartados llevan su motivo y
su evidencia en el informe de fusión. Novedades de la fusión:

- **Validación compartida de respuestas externas (D-02)**:
  `core/respuestas_externas.py` centraliza estado HTTP, JSON, `Content-Type`,
  `Content-Length` y lectura con tope; lo usan el bot, la investigación, la
  búsqueda web y el descargador.
- **Verificación visible en Modelos**: cada modelo instalado enseña si su
  SHA-256 se verificó contra un hash publicado («SHA-256 verificado»), si se
  instaló sin hash publicado («Sin verificación SHA-256») o si no hay
  registro («Verificación no registrada»).
- **Nota honesta (S-02)**: el runtime llama.cpp exige el digest SHA-256 de
  GitHub antes de descargar, pero el digest lo publica el propio GitHub y los
  ZIP no van firmados: la verificación protege contra corrupción en tránsito
  y contra un espejo falso, pero NO contra una cuenta de GitHub comprometida
  que suba un binario malicioso con su propio digest. Lo mismo vale para
  whisper.cpp y Piper (Piper hoy ni siquiera trae digest publicado: se
  verifica por origen exacto + tamaño exacto). Whisper: si GitHub no publica
  `digest` para el paquete, la verificación queda solo en origen exacto +
  tamaño (sin acreditación criptográfica de autenticidad); el SHA-256 real
  del zip queda guardado en el sidecar `.sha256` junto al binario para
  contrastarlo a mano.
- **Pendiente en Windows (V-08)**: la lista de 6 comprobaciones manuales de
  `WINDOWS_MANUAL_CHECKLIST` (`core/hotkey.py`) sigue sin hacerse en un
  Windows real.
- **Correcciones pequeñas**: `build_windows.bat` ya empaqueta `assets` (las
  fuentes DejaVu no iban en el exe); el menú de exportar ya no dice que el
  PDF no conserva emojis (conserva 😀/❤/✓/★/→; solo algunos como ⭐ 🔥 se ven
  como «?»).

## Actualización 1.6.0 — Voz natural, conversación por voz, bot, investigar, atajo global, audios y documentos

- **Voz natural en español (Piper TTS)**: en Ajustes → «Voz de respuesta»
  se elige entre SAPI5 (la voz de Windows, por defecto) y Piper, voz
  es_MX-claude-high (español de México, 100 % local). Se instala con un
  botón desde Ajustes (~81 MB, una sola vez: binario Piper ~21 MB + voz
  ~60 MB). Si Piper no está instalada o falla, «Escuchar» cae a SAPI5.
  El binario no tiene SHA-256 declarado: HuggingFace devuelve 401 y
  GitHub no publica digest, así que se verifica por origen exacto +
  tamaño exacto.
- **Conversación por voz**: nueva página «Conversación» en el menú. Habla
  y MATEO responde por voz en un ciclo continuo: el turno termina por ~2 s
  de silencio, por el botón de parar o con Esc; se le puede interrumpir
  mientras habla. Necesita micrófono, modelo de voz Whisper instalado y un
  modelo de chat instalado.
- **Bot de Discord y Telegram**: MATEO responde en tu servidor o chat con
  el modelo local. Ver «Bot de Discord y Telegram» más abajo: el token va
  solo por variable de entorno, nunca en el código.
- **Investigar a fondo**: nueva página «Investigar» en el menú. Escribe un
  tema, busca en internet (DuckDuckGo), lee las páginas y entrega un
  informe con fuentes; se exporta a MD, PDF o Word. Sin modelo instalado,
  el informe es extractivo: frases copiadas de las fuentes, sin inventar.
- **Atajo global**: en Ajustes → «Atajo global», Ctrl+Alt+M (o una de las
  otras 5 combinaciones) muestra u oculta la ventana desde cualquier app.
  Solo funciona en Windows; en Linux la app arranca igual y Ajustes lo dice.
- **Audios y documentos adjuntos**: al adjuntar un audio (WAV, MP3, OGG,
  M4A, FLAC, OPUS) sale el botón «Transcribir» (Whisper local); al
  adjuntar un documento (PDF, DOCX, XLSX, TXT) sale «Resumir» (con modelo,
  o extractivo sin modelo).
- Suite automatizada: **865 pruebas** (858 aprobadas y 7 omitidas por
  requerir recursos opcionales). Autodiagnóstico: 10/10.

## Bot de Discord y Telegram (1.6.0)

MATEO responde en Discord o Telegram con el modelo local de tu PC. El PC
tiene que estar encendido y MATEO con un modelo instalado; el bot es solo
la puerta de entrada, el cerebro sigue en local.

**Telegram (lo más fácil, sin instalar nada extra):**

1. En Telegram busca **@BotFather** y mándale `/newbot`.
2. Ponle nombre y usuario (tiene que terminar en `bot`, p. ej.
   `mateo_chapo_bot`); BotFather te da un token largo.
3. En Windows, abre una terminal y pon el token solo para esa sesión:
   `set TELEGRAM_TOKEN=tu_token_aqui` (no lo pegues en ningún archivo ni
   en el chat de MATEO).
4. En la misma terminal, desde la carpeta de MATEO:
   `python -m services.bot --telegram`
5. Antes de conectar, comprueba que todo está bien sin conectarte a nada:
   `python -m services.bot --telegram --check` (si falta el token o el
   modelo, sale con código 2 y te dice qué falta).

**Discord:**

1. Entra en https://discord.com/developers/applications → **New
   Application** → ponle nombre → **Create**.
2. En **Bot** → **Reset Token** y copia el token (guárdalo como variable
   de entorno, igual que en Telegram: `set DISCORD_TOKEN=tu_token_aqui`).
3. En la misma página de **Bot**, en **Privileged Gateway Intents**,
   enciende **Message Content Intent** (si no, el bot no ve lo que le
   escriben).
4. En **OAuth2 → URL Generator**, marca el scope **bot** y el permiso
   **Send Messages**, copia la URL generada, ábrela e invita al bot a tu
   servidor.
5. Instala la librería (una sola vez):
   `pip install "discord.py>=2.3,<3"`.
6. Arranca: `python -m services.bot --discord`
   (o `--discord --check` para validar antes de conectar).
7. Con `--model nombre-del-modelo` eliges qué modelo responde; si no lo
   pones, usa el de Ajustes.

**Reglas del token:** va solo por variable de entorno
(`DISCORD_TOKEN` / `TELEGRAM_TOKEN`); MATEO nunca lo escribe en el
código, en Ajustes ni en ningún archivo. Si el token se filtra, se
revoca en el portal de Discord o con `/revoke` en BotFather y se genera
otro. Para parar el bot: Ctrl+C en su terminal.

**Modo privado (recomendado, 1.6.2):** por defecto el bot es público:
cualquiera que lo encuentre puede usar tu modelo local (consume CPU/GPU
y RAM de tu PC). El modo público se queda así por decisión del proyecto,
pero cada vez que el bot arranca en público deja una ADVERTENCIA en el
registro (y `--check` la enseña). Para que solo respondan tus cuentas:

- En la app: Ajustes → Bot → interruptor «Modo privado» y los campos de
  IDs autorizados de Discord y Telegram.
- O con variables de entorno antes de arrancar: `BOT_PRIVATE=1` y
  `DISCORD_ALLOWED_USER_IDS=123,456` / `TELEGRAM_ALLOWED_USER_IDS=789`
  (en Windows, `set BOT_PRIVATE=1` en la misma terminal).
- O en el arranque: `python -m services.bot --telegram --private
  --allow-telegram 789` (igual con `--discord --allow-discord 123,456`).

Tu ID de Telegram lo ves con `@userinfobot`; en Discord, con «Copiar ID
de usuario» (modo desarrollador). Con el modo privado activo y la lista
vacía, el bot no responde a nadie: autoriza al menos tu propio ID.

**Límite por usuario (1.6.8):** aunque el bot sea público, ningún usuario
puede acaparar el modelo: cada uno tiene como mucho 30 respuestas cada 10
minutos; al pasarse, el bot le pide esperar, y cada vez que insiste la
espera se duplica (de 1 minuto a 10 como mucho). Son valores generosos
pensados para no estorbar a nadie que hable normal. Se cambian con
variables de entorno antes de arrancar (`BOT_RATE_LIMIT_MAX=0` lo
desactiva, `BOT_RATE_LIMIT_WINDOW_SECONDS`,
`BOT_RATE_LIMIT_BACKOFF_SECONDS`, `BOT_RATE_LIMIT_BACKOFF_MAX_SECONDS`).
La ayuda (`/help`, `/ayuda`) no cuenta para el límite, y el modo privado
sigue desactivado por defecto: el límite no lo cambia.

## Actualización 1.5.1 — Todos los hallazgos de la revisión arreglados + todo tipo de apps

- **Voz instalable desde la app**: la 1.5.0 tenía el botón de instalar el
  modelo de voz sin cablear (función muerta). Ahora la pestaña Modelos tiene
  su sección «Voz · dictado local» (tiny ≈74 MB, base ≈141 MB) y el error
  del micrófono lleva ahí con un botón. La confirmación es el diálogo propio
  en español, no el de Windows en inglés.
- **Adjuntos**: adjuntar un archivo ya no borra la imagen que tenías puesta
  (ahora acumulan sin duplicar) y la X de cada adjunto quita solo ese, no
  todos. La imagen adjunta ya no se muestra dos veces.
- **Enviar con imagen**: si falta el modelo de visión, el error lo dice
  (antes salía el genérico de «sin modelos»); y ya se puede enviar solo una
  imagen sin texto (usa el prompt «Describe esta imagen»).
- **Exportar**: un chat vacío o que solo tiene un borrador ya no produce un
  PDF vacío (el botón se deshabilita y el exportador lo rechaza con aviso);
  los roles `system`/`tool` salen como «Sistema»/«Herramienta» en los tres
  formatos; el menú avisa de que el PDF conserva acentos, griego, cirílico y
  símbolos comunes (✓ ★ → ❤ 😀) y se cierra antes de abrir el diálogo
  «Guardar como». (Corregido en 1.6.1: antes decía que no conservaba emojis.)
- **Verificaciones reales**: el estado del modelo de visión exige tamaño
  mínimo (un archivo truncado ya no marca «listo»); el binario de voz se
  verifica por origen exacto + tamaño + SHA-256 publicado por GitHub cuando
  existe; el micrófono comprueba su formato antes de grabar; las imágenes
  tienen límite anti-bomba de descompresión (50 MP) y la semilla se valida;
  la búsqueda web distingue «sin resultados» de «DuckDuckGo cambió su
  página»; img2img acepta GIF (primer fotograma) y su fuerza mínima es 10 %.
  Los SHA-256 del modelo de voz y de SD 1.5 ya están declarados con los
  valores reales de HuggingFace (los 9 archivos pequeños de SD 1.5 no son
  LFS y no publican SHA-256: quedan en `None` a propósito).
- **Interfaz**: la ventana arranca en 1200x800 y centrada (antes 1480x920 y
  desbordaba una pantalla de 1280x900); los interruptores de Ajustes
  reaccionan al instante; Modelos tiene filtros «Visión» y «Ligero»; el
  botón «Escuchar» cambia de mensaje sin pulsar dos veces. La navegación
  lenta (~2 s) y el popup del `<select>` negro solo se ven en máquinas
  virtuales sin GPU: son artefactos del entorno, no de la app.
- **Todo tipo de apps**: «Crear aplicación» ahora crea también **API REST
  (FastAPI)**, **bot de Discord**, **bot de Telegram**, **extensión de
  Chrome**, **app de consola / CLI**, **juego Pygame**, **app con base de
  datos SQLite** y **landing page**. En total son 13 tipos, cada uno con
  plantilla, pruebas y deshacer.
- Suite automatizada: **664 pruebas** (656 aprobadas y 8 omitidas por
  requerir recursos opcionales).

## Actualización 1.5.0 — Voz, visión, búsqueda web, editar imágenes, más apps y exportar

- **Entrada de voz (dictado local)**: pulsa el micrófono junto al
  compositor, habla y pulsa otra vez: MATEO transcribe en local con
  whisper.cpp y pone el texto en el compositor para que lo revises antes de
  enviar. La primera vez descarga el motor whisper.cpp (~9 MB) y el modelo
  de voz tiny (~74 MB, español, HuggingFace `ggerganov/whisper.cpp`, MIT);
  después funciona sin internet. Si no hay micrófono o falta el modelo, la
  app avisa y no se rompe nada. No se envía audio a ningún servidor.
- **Visión**: MATEO ya puede ver imágenes. Instala «MATEO Visión Qwen2-VL
  7B» (5,6 GB: modelo 4,36 GB + proyector mmproj 1,26 GB, repo
  `bartowski/Qwen2-VL-7B-Instruct-GGUF`, ambos con SHA-256 verificado) desde
  la pestaña Modelos y usa el botón «Adjuntar imagen» del chat (máx. 4 por
  mensaje) para que describa fotos, capturas o documentos. Sin ese modelo,
  al enviar una imagen MATEO te dice qué falta en vez de fallar en silencio.
- **Búsqueda web**: el modelo puede buscar en internet con DuckDuckGo (sin
  clave ni registro) cuando preguntes por algo actual: noticias, precios,
  estrenos o datos posteriores a su entrenamiento. Los resultados llegan con
  título, dirección y resumen, y el modelo cita la fuente. Está **apagada
  por defecto** en Ajustes → Búsqueda web: es la única función de MATEO que
  sale a internet; todo lo demás sigue siendo 100 % local.
- **Editar una imagen (img2img)**: en la página Imágenes, además de generar
  desde cero, puedes transformar una foto o una imagen que ya tengas: elige
  la imagen, describe el cambio y ajusta la fuerza (0 % la deja casi igual,
  100 % la rehace casi por completo). Usa el mismo modelo Stable Diffusion
  1.5 que la generación, así que no hay que descargar nada más; la imagen
  original nunca se modifica y el resultado se guarda como un archivo nuevo
  (`editada-….png`) en `workspace/images/`.
- **Más tipos de aplicación**: «Crear aplicación» ahora crea también apps
  **React (Vite)**, **juegos HTML5 (canvas)** y **apps de escritorio
  (PySide6)**. React necesita Node.js instalado (`npm install` y
  `npm run dev`); el juego se abre directo en el navegador; la app de
  escritorio necesita `pip install -r requirements.txt` y se ejecuta con
  `python main.py`. Cada tipo trae sus pruebas: `npm test` en React y en el
  juego, `python -m pytest -q` en escritorio.
- **Exportar conversaciones**: desde cualquier chat, botón **Exportar** sobre
  el cuadro de escritura: **PDF** (para leer o imprimir), **Word (.docx)**
  (documento editable) o **Excel (.xlsx)** (una fila por mensaje, con fecha
  y autor). Se guarda donde elijas con el diálogo "Guardar como". Los
  acentos se conservan en los tres formatos; en el PDF los emojis se
  sustituyen por `?`.
- Suite automatizada: **557 pruebas** (548 aprobadas y 9 omitidas por
  requerir recursos opcionales).

### Qué puede y qué no puede hacer MATEO (1.6.0)

**Puede:** chatear 100 % en local; escuchar tu voz y transcribirla en local
(whisper.cpp); hablarte con voz natural en español de México (Piper TTS,
se instala desde Ajustes) o con la voz de Windows (SAPI5); mantener una
conversación por voz continua (página «Conversación»: habla, espera el
silencio y responde; Esc o el botón paran); responder en Discord y Telegram
con el modelo local (`python -m services.bot --discord/--telegram`, token
solo por variable de entorno); investigar un tema en internet y entregar
un informe con fuentes exportable a MD, PDF o Word (página «Investigar»);
mostrar u ocultar la ventana con Ctrl+Alt+M desde cualquier app (solo
Windows); transcribir audios adjuntos (WAV, MP3, OGG, M4A, FLAC, OPUS) y
resumir documentos adjuntos (PDF, DOCX, XLSX, TXT); ver imágenes con el
modelo de visión instalado; buscar en internet con DuckDuckGo (solo si
enciendes el interruptor en Ajustes); buscar en tus documentos, memoria y
tareas con tool calling; indexar conocimiento local; modo Developer con
diff, respaldo, pruebas y deshacer; crear aplicaciones web, Python, React,
juegos HTML5 y de escritorio, API REST (FastAPI), bots de Discord y
Telegram, extensiones de Chrome, apps de consola, juegos Pygame, apps con
SQLite y landing pages, desde un prompt; generar y editar imágenes en local
(con el modelo SD 1.5 instalado); exportar chats a PDF, Word y Excel;
publicar una API local compatible con OpenAI; leer en voz alta (SAPI5 o
Piper); plugin de Roblox que habla solo con localhost.

**«Crear aplicación» no puede:** apps móviles nativas (Android/iOS:
necesitan Android Studio/Xcode, sus SDK y emuladores, y firmar la app);
juegos Unity/Unreal (necesitan su editor, sus proyectos binarios y sus
assets; aquí solo se generan archivos de texto); publicar en tiendas
(Chrome Web Store, Play Store y App Store exigen cuentas de pago, firma y
revisión: desde aquí solo se genera el código); crear cuentas, bots o tokens
automáticamente (el bot de Discord/Telegram lo creas tú y pegas su token
como variable de entorno; MATEO nunca escribe un token en el código);
poner la app en internet (todo se sirve solo en `localhost`, no hay
despliegue); crear proyectos fuera de la carpeta abierta (las rutas fuera
se bloquean: para una app nueva, abre una carpeta vacía como proyecto);
convertir la app en un `.exe` instalable (no hay empaquetado); ni apps que
necesiten servicios de pago o cuentas externas (las plantillas solo usan lo
local y gratuito: SQLite y librerías open source).

**No puede:** generar vídeo; editar una zona marcada de una imagen
(inpainting); búsqueda semántica (el conocimiento local es FTS5, palabra
exacta); instalar voces nuevas de SAPI5 desde la interfaz; la imagen
adjuntada no queda guardada en el hilo del chat (solo el texto). Los modelos
sin filtro responden peticiones que el alineado rechaza y se inventan cosas
con más soltura: trata su salida como borrador, no como fuente. El atajo
global no funciona en Linux (solo Windows). El bot de Discord/Telegram no
funciona con el PC apagado ni sin modelo instalado, no crea el bot ni el
token por ti (los creas tú en el portal de Discord o con BotFather) y
recuerda solo los últimos 10 intercambios de cada chat mientras está
corriendo (al reiniciar el bot se olvida todo). «Investigar a fondo» sin
modelo instalado entrega un resumen extractivo (frases de las fuentes),
no un informe redactado; y si DuckDuckGo cambia su página o no hay
internet, falla con aviso en vez de inventar resultados. La voz Piper
solo tiene una voz en español (es_MX-claude-high): no hay más voces ni
otros idiomas desde la interfaz. La conversación por voz necesita
micrófono y modelo de voz Whisper; en un PC sin micrófono no arranca.

## Actualización 1.4.3 — Modelos sin filtro

- Nueva pestaña **Modelos → Sin filtro** con cinco variantes abliteradas de
  Qwen2.5 y Qwen3 (3B, 7B, Coder 7B, Qwen3 8B y 14B), con aviso 18+.
- Los cinco declaran el SHA-256 publicado por HuggingFace: la descarga se
  verifica y se descarta si el archivo no coincide.
- Nuevo `tools/instalar_modelo.py` para instalar cualquier modelo del catálogo
  sin abrir la ventana (`--listar` muestra los ids).
- Corregida la detección de RAM: un `Get-CimInstance` restringido devolvía 0 y
  hacía que un equipo de 32 GB se clasificara como «Básico».

## Actualización 1.4.0 — Signature UI

- Rediseño de la bienvenida, tarjetas de acción, mensajes y compositor.
- La experiencia prioriza crear, resolver y entender sin saturar al usuario.

## Actualización 1.3.1 — Focus UI

- La barra lateral prioriza Chat y agrupa las herramientas avanzadas en «Más».
- Developer, Modelos, Papelera y Ajustes siguen disponibles sin saturar la primera pantalla.

## Actualización 1.3.0 — Self-healing Developer

- Developer puede analizar la salida de pruebas fallidas y generar una nueva
  propuesta de reparación.
- La reparación conserva el flujo seguro: diff, confirmación, respaldo,
  aplicación y verificación.
- No modifica archivos directamente a partir del error de una prueba.

## Actualización 1.2.0 — Local Knowledge

- Búsqueda híbrida local con FTS5 y ranking por cobertura, ruta, frase y relevancia.
- Normalización de acentos, plurales y formas frecuentes en español e inglés.
- No requiere enviar documentos a internet ni descargar otro servicio.
- El sistema de conocimiento conserva sus límites de tamaño y privacidad.

## Actualización 1.1.0 — Intelligent Routing

- Router automático por intención: conversación general, programación,
  razonamiento y visión.
- Selección de modelo Coder, razonador o multimodal cuando existe uno instalado.
- Aviso transparente cuando MATEO cambia de modelo y explicación del motivo.
- La petición con imágenes adjuntas puede seleccionar un modelo de visión.

## Versión final 1.4.0

- Flujo Developer completo: analizar, planificar, generar cambios, revisar diff,
  aplicar con respaldo, probar y deshacer.
- API local compatible con OpenAI protegible con API key.
- Tool calling con límites contra bucles y llamadas duplicadas.
- Parámetros modernos de inferencia para modelos recientes.
- Instalador con validación de descargas, GGUF y paquetes ZIP.
- Tema claro corregido y validado para mantener contraste en toda la interfaz.
- Suite automatizada: **470 pruebas aprobadas y 8 omitidas por requerir recursos opcionales**.

## Novedades RC25 — Developer Verify

- Nuevo flujo **Aplicar y probar** para ejecutar las pruebas del proyecto después de confirmar cambios.
- Detecta automáticamente pytest, npm, Cargo y Go.
- Registra si las pruebas pasaron, fallaron, agotaron el tiempo o no se pudieron ejecutar.
- Mantiene el respaldo y el deshacer disponibles aunque las pruebas fallen.

## Novedades RC24 — Agent Core

- La API local compatible con OpenAI puede protegerse con una clave Bearer.
- Al publicar la API desde la interfaz se genera una clave criptográficamente segura si no existe.
- El endpoint local conserva el acceso solo por `127.0.0.1` y la clave no se envía a servicios externos.
- Se bloquean llamadas duplicadas de herramientas para evitar bucles y escrituras repetidas.
- El motor asigna IDs válidos a llamadas de herramientas defectuosas para mantener el historial compatible.

## Novedades RC23

- Parámetros modernos de llama.cpp disponibles para integraciones: `top_k`, `min_p`, `presence_penalty`, `frequency_penalty` y `seed`.
- Compatible con `chat_template_kwargs`, incluido `enable_thinking` para modelos recientes como Qwen3.
- Descargas del runtime con validación reforzada contra enlaces simbólicos y rutas inseguras dentro de ZIP.
- El actualizador del runtime sigue consultando las releases oficiales de llama.cpp en el momento de instalar.

## Novedades RC22

- Rediseño visual del estudio: jerarquía más clara, superficies con profundidad sutil y estados del motor más visibles.
- Barra de estado de privacidad local y accesos rápidos visibles.
- Barra lateral compactable y comportamiento responsive para ventanas estrechas.
- Mejoras de foco, hover, accesibilidad visual y composición del chat.
- Se mantiene la arquitectura local, la seguridad y todas las funciones existentes.
- Landing page incluida en `landing/` con estética negra tecnológica, verde Liquid Glass y demo interactiva.

MATEO es un asistente de IA local para Windows. Las conversaciones, documentos y modelos permanecen en el equipo; no usa servicios externos para generar respuestas.

## Inicio rápido

1. Ejecuta `instalar.bat` una vez.
2. Abre `ejecutar.bat`.
3. Entra en **Modelos**.
4. Pulsa **Instalar recomendado**.
5. Confirma la descarga del motor y del modelo.
6. Espera a que termine y selecciona el modelo.
7. Abre **Chat**.

La instalación recomendada descarga llama.cpp desde su repositorio oficial y Qwen2 7B Instruct GGUF desde el repositorio oficial de Qwen. Internet solo se necesita para esa descarga; la inferencia posterior es local.

### Diagnóstico sin abrir la ventana

Si la aplicación no arranca, estos comandos dicen por qué:

```
.venv\Scripts\python.exe main.py --selftest      # comprueba la instalación
.venv\Scripts\python.exe main.py --diagnostico   # informe técnico para enviar
.venv\Scripts\python.exe main.py --reparar-db    # aparta una base que no abre
.venv\Scripts\python.exe main.py --version       # versión instalada
```

Si el error es `sqlite3.OperationalError: unable to open database file`, MATEO
ahora reintenta la apertura y, si sigue fallando, muestra un mensaje con la
ruta. Las dos causas habituales son una **carpeta con permisos restringidos**
(por ejemplo, una carpeta marcada como «integridad baja» por un sandbox) y un
antivirus bloqueando la escritura. En el primer caso, copia la carpeta de MATEO
fuera de esa ubicación (por ejemplo `C:\MATEO`) y ejecútala desde ahí; la base
de datos no se toca, solo cambia de sitio.

La carpeta de datos se puede mover con la variable `MATEO_HOME`:

```
set MATEO_HOME=D:\MATEO-datos
```

Las mismas comprobaciones están en **Ajustes → Comprobar instalación**, con un
botón, para quien prefiera no tocar la consola. `ejecutar.bat` ejecuta el
autodiagnóstico automáticamente si MATEO termina con error.

## Funciones

- llama.cpp integrado y administrado automáticamente.
- **Herramientas**: el modelo decide cuándo buscar en tus documentos, leer un archivo del proyecto, consultar tus tareas o mirar tu memoria, en lugar de pedirte los datos.
- **API local compatible con OpenAI**: publica el modelo en un puerto fijo para que otras aplicaciones del equipo lo usen (desactivada por defecto).
- **Crear aplicación**: en Developer, describe la app, elige web, Python, React, juego HTML5 o escritorio y crea el proyecto con plan visible, diff, respaldo, pruebas y deshacer.
- **Voz**: dicta por micrófono y MATEO transcribe en local con whisper.cpp.
- **Visión**: adjunta imágenes en el chat con el modelo de visión instalado.
- **Búsqueda web**: el modelo puede buscar en DuckDuckGo (apagada por defecto, Ajustes → Búsqueda web).
- **Exportar**: guarda cualquier chat en PDF, Word o Excel.
- **Imágenes**: genera imágenes en local con Stable Diffusion 1.5 (opcional, descarga bajo demanda de ~4,3 GB; requiere `diffusers` + `torch` con CUDA) y transforma imágenes que subas (img2img).
- **Catálogo de 23 modelos abiertos** (0,6 GB a 18 GB) y **buscador de HuggingFace** para instalar cualquier GGUF publicado, también los que salgan después de esta versión.
- Instalación guiada, progreso, reanudación de descargas interrumpidas e importación manual de GGUF.
- Validación real de cada descarga: firma GGUF, tamaño mínimo y SHA-256 verificado siempre (las 23 entradas del catálogo declaran su hash publicado, salvo el modelo de voz y el de difusión, cuyos hashes se guardan tras la primera descarga verificada).
- Detección de CPU, RAM, GPU, VRAM y CUDA, con número de hilos calculado a partir de los núcleos físicos.
- Recomendación de modelo según el hardware y aviso cuando un modelo no cabe en la memoria disponible.
- Configuración automática por perfil de hardware y cadena de reintentos del motor (sin flash-attn, con contexto reducido, solo CPU).
- Chats SQLite con búsqueda, favoritos, papelera, renombrado y exportación a Markdown, texto o JSON.
- Título automático de conversación generado por el modelo.
- **Memoria**: datos que MATEO tiene en cuenta en todas las conversaciones (Ajustes → Memoria).
- **Tareas**: lista de pendientes local (Ajustes → Tareas).
- **Conocimiento local**: indexa PDF, DOCX, XLSX, texto y código; MATEO busca ahí antes de responder y cita el archivo (Ajustes → Conocimiento local).
- **Copias de seguridad** con la API de backup de SQLite (consistentes incluso con WAL activo) y poda automática a las 10 más recientes.
- **Proyectos**: índice de archivos con caché, planes, `diff`, aplicación atómica de cambios y **deshacer** desde el snapshot.
- **Terminal restringida** con lista blanca, sin shell, registrada en el archivo de auditoría.
- Lectura en voz alta con SAPI5 (sin internet) y adjuntar hasta 4 imágenes para modelos multimodales.
- Datos en `%LOCALAPPDATA%\MATEO`.

## Catálogo de modelos

MATEO no incluye modelos: los descarga el usuario desde HuggingFace. Hay dos formas de conseguir uno.

### Catálogo curado (Modelos → Catálogo local)

22 entradas con datos **verificados contra la API de HuggingFace** (nombre exacto del archivo, tamaño real, licencia y repositorio), agrupadas por familia y filtrables por uso:

| Familia | Modelos | Tamaños |
| --- | --- | --- |
| Qwen3 | Nano 0.6B, 1.7B, 4B, 8B, 14B, 30B MoE, 32B | 0,6 – 18,4 GB |
| Qwen2.5 | Mini General/Coder 1.5B, Balanced General/Coder 3B, Coder 7B, Coder 14B | 1,2 – 8,4 GB |
| Qwen2 | General 7B | 5,1 GB |
| DeepSeek | Razonador R1 8B (MIT), R1 Distill 14B | 4,7 – 8,4 GB |
| Mistral | Mistral Nemo 12B | 7,0 GB |
| Sin filtro | Abliterados 3B, 7B, Coder 7B, Qwen3 8B y 14B | 1,8 – 8,4 GB |

Criterios de inclusión, para que no haya sorpresas legales ni instalaciones que fallen:

- **Solo repositorios públicos sin *gating*.** Los que piden iniciar sesión (Llama oficial de Meta, GLM, Qwen3-Coder) devuelven 401 y romperían la instalación; se pueden instalar igualmente con el buscador, que avisa de que requieren cuenta.
- **Solo licencias Apache-2.0 o MIT.** Quedan fuera Llama (licencia comunitaria de Meta, con requisitos de atribución y límite de 700 M de usuarios) y Gemma (términos de uso propios), para no arrastrar obligaciones legales al proyecto.
- **Un único archivo por modelo.** Qwen publica también el archivo completo del Coder 7B, así que ya no hace falta descargar dos partes y unirlas con `llama-gguf-split.exe`: antes, si faltaba el separador, esa instalación fallaba.

Cada tarjeta muestra el tamaño, la RAM recomendada y la licencia, marca lo que ya está instalado y **avisa si el modelo no cabe en tu equipo**. El botón «Ficha» abre el repositorio en el navegador para leer la licencia completa antes de descargar.

### Modelos sin filtro (18+)

La pestaña **Sin filtro** añade cinco variantes «abliteradas» de las mismas bases Qwen2.5 y Qwen3. La abliteración elimina del modelo la dirección de activación asociada al rechazo: conserva el idioma, el código y la plantilla de chat, pero deja de esquivar peticiones que el modelo alineado rechaza. Puede producir contenido explícito, vulgar o directamente incorrecto sin avisar.

| Modelo | Base | Tamaño | RAM mínima |
| --- | --- | --- | --- |
| MATEO Sin filtro 3B | Qwen2.5-3B abliterado | 1,8 GB | 8 GB |
| MATEO Sin filtro 7B | Qwen2.5-7B abliterado | 4,4 GB | 12 GB |
| MATEO Sin filtro Coder 7B | Qwen2.5-Coder-7B abliterado | 4,4 GB | 12 GB |
| MATEO Sin filtro Qwen3 8B | Qwen3-8B abliterado v2 | 4,7 GB | 12 GB |
| MATEO Sin filtro 14B | Qwen2.5-14B abliterado v2 | 8,4 GB | 20 GB |

- Son **Apache-2.0, públicos y sin *gating***, igual que el resto del catálogo: si algún día uno desaparece o pasa a pedir cuenta, la descarga devolverá 404/401 y la interfaz lo dirá.
- Los cinco **declaran el SHA-256** que publica HuggingFace. Si el archivo descargado no coincide, se borra y se aborta la instalación.
- MATEO **no cambia su prompt ni sus herramientas** al usar uno de estos modelos: siguen aplicando las mismas reglas de honestidad y de confirmación de acciones. La diferencia está solo en el modelo.
- Instalación sin interfaz: `python tools/instalar_modelo.py --listar` y luego `python tools/instalar_modelo.py sin-filtro-7b`.

### Buscador de HuggingFace (Modelos → Buscar más modelos)

El catálogo curado caduca: cuando se escribió esta versión ya existían Qwen3.5 y Qwen3.8, que no están en él. Por eso hay un buscador que consulta la API pública de HuggingFace en el momento:

1. Escribe un término (`Qwen3`, `Mistral`, `Gemma`, `DeepSeek`…).
2. Aparecen los repositorios GGUF ordenados por descargas, con su fecha de actualización y si requieren cuenta.
3. Abre uno para ver sus archivos con el **tamaño real** de cada uno.
4. Instala el que quieras; MATEO valida la firma GGUF antes y después de descargar.

El buscador filtra los archivos que no sirven por sí solos: oculta las partes de modelos divididos (`-00001-of-00002`) y avisa si eliges un proyector de visión (`mmproj`) en lugar del modelo. El identificador del repositorio y el nombre del archivo se validan de forma estricta antes de construir la URL de descarga.

### Recomendación automática

La tarjeta superior propone el modelo que mejor encaja con tu equipo. La elección se hace por **perfil de hardware**, no solo por tamaño: un 32B Q4 cabe en 32 GB de RAM pero en CPU genera a 2-3 tokens/s, así que no se recomienda. El perfil ya pondera RAM (capacidad) y VRAM (velocidad).

| Perfil | General | Programación | Razonamiento |
| --- | --- | --- | --- |
| Básico | Balanced General 3B | Balanced Coder 3B | Balanced General 3B |
| Equilibrado | Qwen3 8B | Coder 7B | R1 8B |
| Recomendado / Avanzado | Qwen3 14B | Coder 14B | R1 Distill 14B |
| Extremo | Qwen3 32B | Coder 14B | R1 Distill 14B |

## Novedades RC13

Hasta RC12, MATEO **solo hablaba**: recibía texto y devolvía texto. Todo lo que sabía hacer de verdad —buscar en tus documentos, leer un archivo, consultar tus tareas— lo decidía la interfaz. Ahora lo decide el modelo. Es el cambio que separa un chatbot de un asistente.

### El modelo ya puede usar herramientas

MATEO expone sus capacidades al modelo en el formato de *tool calling* de OpenAI, que `llama-server` entiende con el flag `--jinja`. Cuando preguntas por tus apuntes, el modelo **pide** buscar en el índice local; MATEO ejecuta la búsqueda, le devuelve el resultado y el modelo redacta la respuesta con ese material. Si no encuentra nada, lo dice en lugar de inventárselo.

Herramientas disponibles:

| Herramienta | Para qué |
| --- | --- |
| `buscar_en_conocimiento` | Busca en tus PDF, Word, Excel y notas indexados |
| `buscar_en_conversaciones` | Busca en chats anteriores |
| `consultar_memoria` / `guardar_memoria` | Lee y guarda datos permanentes |
| `listar_tareas` / `crear_tarea` | Consulta y añade tareas |
| `listar_proyecto` / `leer_archivo` | Explora el proyecto abierto |
| `ejecutar_comando` | Comandos de la lista blanca (solo si activas la terminal) |

Detalles de implementación que importan:

- **Las rondas intermedias no emiten texto.** Un modelo pequeño escribe un preámbulo («voy a buscar en tus documentos…») que se descartaría al continuar el bucle. En su lugar, la interfaz muestra un aviso de qué herramienta está usando, que es lo que de verdad informa.
- **Límite de 4 rondas.** En la última se retiran las herramientas para que el modelo responda con lo que ya tiene en vez de seguir pidiendo cosas indefinidamente.
- **`leer_archivo` no puede salir del proyecto**: reutiliza el bloqueo de rutas del modo Developer, así que ni con `..` ni con rutas absolutas se lee nada de fuera.
- **Todo queda en el archivo de auditoría**, incluidos los intentos bloqueados.
- Se puede desactivar en Ajustes → Herramientas del modelo.

### JSON imposible de romper

El modo Developer pedía JSON y luego reparaba la salida con un analizador tolerante. Ahora se le pasa el **esquema al motor**, que aplica decodificación restringida: el modelo no *puede* emitir una coma de más ni una llave sin cerrar.

Verificado en el motor real: la misma petición sin forzar devolvía prosa en lugar de JSON; con el esquema, siempre JSON válido. Si tu build de `llama-server` no admite el esquema, MATEO baja un escalón solo (esquema → objeto → sin forzar) en vez de romper el chat.

### API local compatible con OpenAI

`llama-server` ya expone un endpoint compatible con OpenAI; MATEO simplemente lo escondía en un puerto aleatorio. Ahora puedes **publicarlo en un puerto fijo** (Ajustes → API local) y cualquier programa de tu equipo puede usar tu modelo: editores de código, extensiones, scripts, `curl`.

```
curl http://127.0.0.1:8080/v1/models
```

Está **desactivada por defecto** y se explica por qué: mientras esté activa, cualquier programa del equipo puede hablar con el modelo. Al activarla, el motor se mantiene vivo aunque no estés chateando, y al desactivarla se libera el puerto de verdad.

### Rediseño visual

El archivo de estilos tenía 28 KB y **ni una sola transición ni una animación**: la interfaz se sentía muerta. RC13 añade una capa de diseño encima, sin tocar la estructura:

- **Paleta con profundidad.** El fondo oscuro era gris neutro plano (`#191919`/`#242424`); ahora es un azul-carbón con capas más separadas entre sí. Los colores de estado se oscurecen en tema claro, donde el verde y el ámbar se lavaban.
- **Microinteracciones.** Todo lo pulsable responde: hover, pulsación, elevación de tarjetas, barra lateral con acento deslizante.
- **Anillo de foco.** No había ninguno, así que navegar con el teclado era a ciegas.
- **Animaciones con criterio.** Entrada de mensajes, menús, avisos, y un brillo deslizante en la barra de progreso para que una descarga larga no parezca congelada.
- **Barra de desplazamiento propia**, que antes era la del sistema y desentonaba.
- **`prefers-reduced-motion` respetado**: quien tenga activada la reducción de movimiento no ve ninguna animación.
- **Escala de radios, elevación y tiempos** como tokens, en lugar de ocho sombras y siete radios inventados por cada bloque.

### Pensado para quien no eres tú

Todo lo de arriba son funciones. Esto es otra cosa: lo que hace falta para que
un desconocido pueda usar MATEO sin que tengas que sentarte a su lado.

**Primer arranque.** Antes, alguien abría MATEO sin modelo, veía un chat vacío,
escribía algo y recibía «instala un modelo local». Ahora aparece una pantalla de
bienvenida que explica qué es esto en tres frases, enseña el hardware que ha
detectado, propone el modelo que le conviene con su tamaño y su requisito de RAM,
y lo instala desde ahí mismo con la barra de progreso. Si prefiere elegir, tiene
un atajo a los 22 modelos o a importar un GGUF que ya tenga.

**Comprobar instalación.** Un botón en Ajustes que ejecuta las mismas diez
comprobaciones que `main.py --selftest` —carpetas, base de datos, motor, modelos,
hardware, contexto, enrutador, terminal, herramientas y API— y las enseña una por
una con su punto verde o rojo. Cuando algo va mal, el usuario ve *qué* va mal en
lugar de «no funciona».

**Informe de diagnóstico.** Genera un archivo con versiones, hardware, recuentos
y resultados. **No lleva conversaciones, ni títulos, ni memorias, ni tareas** —
hay una prueba que lo verifica metiendo contenido reconocible en la base de datos
y buscándolo después dentro del informe. Es la diferencia entre «se me cierra» y
un informe que se puede leer.

**Registro de fallos.** Si MATEO se cierra solo, deja la traza escrita, incluidos
los fallos dentro de hilos (que por defecto mueren en silencio sin pasar por el
capturador principal). Al arrancar de nuevo, avisa de que la sesión anterior
terminó mal y de dónde está el informe.

**Comandos sin ventana**, para cuando la aplicación ni arranca:

```
python main.py --selftest       Comprueba la instalación
python main.py --diagnostico    Genera el informe para enviar
python main.py --version        Versión instalada
```

### Pensado para quien no eres tú

Todo lo de arriba son funciones. Esto es otra cosa: lo que hace falta para que
un desconocido pueda usar MATEO sin que tengas que sentarte a su lado.

**Primer arranque.** Antes, alguien abría MATEO sin modelo, veía un chat vacío,
escribía algo y recibía «instala un modelo local». Ahora aparece una pantalla de
bienvenida que explica qué es esto en tres frases, enseña el hardware que ha
detectado, propone el modelo que le conviene con su tamaño y su requisito de RAM,
y lo instala desde ahí mismo con la barra de progreso. Si prefiere elegir, tiene
un atajo a los 22 modelos o a importar un GGUF que ya tenga.

**Comprobar instalación.** Un botón en Ajustes que ejecuta las mismas diez
comprobaciones que `main.py --selftest` —carpetas, base de datos, motor, modelos,
hardware, contexto, enrutador, terminal, herramientas y API— y las enseña una por
una con su punto verde o rojo. Cuando algo va mal, el usuario ve *qué* va mal en
lugar de «no funciona».

**Informe de diagnóstico.** Genera un archivo con versiones, hardware, recuentos
y resultados. **No lleva conversaciones, ni títulos, ni memorias, ni tareas** —
hay una prueba que lo verifica metiendo contenido reconocible en la base de datos
y buscándolo después dentro del informe. Es la diferencia entre «se me cierra» y
un informe que se puede leer.

**Registro de fallos.** Si MATEO se cierra solo, deja la traza escrita, incluidos
los fallos dentro de hilos (que por defecto mueren en silencio sin pasar por el
capturador principal). Al arrancar de nuevo, avisa de que la sesión anterior
terminó mal y de dónde está el informe.

**Comandos sin ventana**, para cuando la aplicación ni arranca:

```
python main.py --selftest       Comprueba la instalación
python main.py --diagnostico    Genera el informe para enviar
python main.py --version        Versión instalada
```

### Otras mejoras de RC13

- **Versión 1.0.0-rc13** en los tres sitios donde se declara (una prueba impide que vuelvan a separarse).
- **17 ajustes** en la configuración, con validación de rango también para el puerto.
- **478 pruebas** (más 4 de integración con el motor real, desactivadas por defecto).

## Novedades RC12

Esta release se centra en tres cosas: arreglar defectos que impedían que algunas funciones hicieran lo que prometían, completar lo que el README anunciaba pero no tenía interfaz, y endurecer la seguridad y la robustez.

### Defectos corregidos

- **El título automático de los chats no se generaba nunca.** `_maybe_autoname` lanzaba un hilo que intentaba tomar el mismo lock que el hilo principal todavía retenía, así que su `acquire(blocking=False)` fallaba siempre y el nombre se quedaba en el recorte de la primera frase. Ahora se ejecuta al terminar la respuesta, ya sin el lock, y solo si el usuario no ha seguido escribiendo.
- **El conocimiento local no se consultaba nunca.** `KnowledgeIndex()` se instanciaba en cada mensaje y abría una conexión SQLite nueva que no se cerraba jamás: el proceso acumulaba descriptores de archivo durante toda la sesión. Ahora la instancia es compartida, la conexión es perezosa y se cierra al salir. Además, la búsqueda se puede desactivar desde Ajustes y respeta un presupuesto de tokens.
- **La búsqueda FTS5 fallaba en silencio.** Una pregunta con paréntesis, comillas o un `*` rompía el `MATCH` y el `except` devolvía cero fuentes aunque hubiera documentos indexados. Ahora cada término se entrecomilla.
- **Los enlaces del markdown permitían ejecutar JavaScript.** `[x](javascript:alert(1))` generaba un `href` ejecutable dentro del motor de Qt. Ahora solo se aceptan `http`, `https` y `mailto`; el resto se muestra como texto con un aviso.
- **Las citas en bloque no se renderizaban.** El texto se escapaba a `&gt;` antes de buscar el patrón de cita, así que `> texto` salía como párrafo literal.
- **El renderizado del chat era O(n²).** Cada token reconstruía la lista completa de mensajes. Ahora solo se parchea la burbuja en curso.
- **Se perdía la respuesta a medias.** `engine.chat()` solo capturaba `ConnectionError`; un `ReadTimeout` o un `ChunkedEncodingError` a mitad del streaming descartaban todo el texto ya generado. Ahora se captura cualquier `RequestException` y se conserva lo recibido.
- **Errores de arranque del motor sin ninguna pista.** El `stderr` de llama-server iba a `DEVNULL`, así que un fallo de memoria se veía como "llama-server terminó inesperadamente al iniciar". Ahora se lee en un hilo (evitando además que el proceso se bloquee al llenarse el pipe) y se traduce a un mensaje accionable en español.
- **El reintento sin `--flash-attn` borraba argumentos legítimos.** `[a for a in args if a not in ('--flash-attn','on')]` eliminaba cualquier elemento igual a `'on'`, incluido un modelo con ese nombre. Ahora los argumentos se construyen de forma declarativa.
- **Una página de error HTML podía instalarse como modelo.** Bastaba con que el archivo terminara en `.gguf`. Ahora se valida la firma `GGUF` antes de copiar y después de descargar, y el importador avisa si ya existe un modelo con ese nombre en lugar de sobrescribirlo.
- **Las lecturas de la base de datos no estaban protegidas.** Solo las escrituras tomaban el lock, así que un hilo de fondo podía escribir mientras la interfaz leía. Ahora todas las operaciones pasan por un lock reentrante.
- **La búsqueda de conversaciones era O(n·m).** Traía todos los mensajes de todos los chats a memoria para filtrar en Python. Ahora se resuelve en SQL con `LIKE` (y con `%` y `_` escapados, que antes se interpretaban como comodines).
- **El proyecto se reescanaba en cada emisión de estado.** Crear un chat, renombrar o enviar un mensaje recorrían el árbol de directorios entero. Ahora el índice se cachea por ruta y fecha de modificación.
- **`settings.json` corrupto dejaba la aplicación sin arreglo.** Ahora se aparta como `.json.corrupto` y se avisa. Además los valores se sanean y se acotan al rango válido al cargar y al guardar.
- **Las copias de seguridad podían estar incompletas.** Copiaban `mateo.db` con `copy2`, ignorando que con WAL las últimas escrituras viven en `mateo.db-wal`. Ahora se usa la API de backup de SQLite, que produce un archivo consistente.
- **El número de versión estaba desincronizado en tres sitios.** `VERSION` decía rc11, el título de la ventana "MATEO Studio RC9" y el instalador rc9. Ahora `core/version.py` es la única fuente y una prueba impide que vuelvan a separarse.
- **Un `print()` en una compilación `--windowed` lanzaba `AttributeError`** porque `sys.stdout` es `None`. `--version` y `--selftest` fallaban justo en el ejecutable que se distribuye.
- **`nvidia-smi` podía guardar su propio mensaje de error como nombre de la GPU.** Si el controlador no responde, nvidia-smi imprime "Failed to initialize NVML" en stdout; ese texto acababa mostrándose como modelo de tarjeta gráfica.
- **Dos cambios aplicados en el mismo segundo compartían carpeta de respaldo** y el segundo pisaba al primero. Igual con las copias de seguridad.

### Funciones que ya existían pero no tenían interfaz

El README anunciaba memoria, tareas, conocimiento local, copias de seguridad y terminal restringida. El código estaba en su sitio, pero no había ninguna forma de llegar a él desde la aplicación. Ahora todo eso está en Ajustes y Developer:

- **Conocimiento local**: añadir documentos (se copian a la carpeta de conocimiento), reindexar, quitar uno, vaciar el índice, ver cuántos fragmentos hay indexados y abrir la carpeta.
- **Memoria**: añadir y eliminar datos persistentes.
- **Tareas**: añadir, marcar como hecha y eliminar.
- **Copias de seguridad**: crear una copia ahora, ver las últimas y abrir la carpeta.
- **Terminal restringida**: activarla en Ajustes y ejecutar comandos de la lista blanca desde Developer, con ejemplos de un clic y la salida en pantalla.
- **Deshacer cambios**: restaurar los archivos tal y como estaban antes del último cambio aplicado.
- **Regenerar respuesta**: volver a pedir la última respuesta sin reescribir la pregunta.
- **Perfil de personalidad**: selector entre Programador, Profesor, Investigador, General, Rápido y Profundo (antes se guardaba en la configuración pero no se podía cambiar).
- **Interruptor del título automático** y **número de fuentes** que usa el conocimiento en cada respuesta.
- **Estado del motor** en la cabecera y en Ajustes, con botones para reiniciarlo o detenerlo.
- **Exportar** a Markdown, texto o JSON según el formato elegido en el diálogo (antes siempre escribía Markdown).

### Catálogo de modelos: de 6 a 17, y abierto a cualquiera

- **17 modelos verificados** en lugar de 6, con datos comprobados uno a uno contra la API de HuggingFace (nombre exacto del archivo, tamaño real, licencia y repositorio). Se añaden las familias Qwen3 (0.6B, 1.7B, 4B, 8B, 14B, 30B MoE y 32B), Qwen2.5-Coder 14B, los razonadores DeepSeek R1 (8B y 14B) y Mistral Nemo 12B.
- **Buscador de HuggingFace**: consulta la API pública en el momento y permite instalar cualquier GGUF publicado, incluidos los que no existían cuando se escribió esta versión. Sin esto, el catálogo caduca en meses: al preparar esta release ya existían Qwen3.5 y Qwen3.8.
- **Recomendación por perfil de hardware**, no solo por tamaño. Un 32B Q4 cabe en 32 GB de RAM, pero en CPU genera a 2-3 tokens/s; el perfil ya pondera RAM y VRAM, así que la recomendación no lleva al usuario a una experiencia inservible.
- **Aviso de memoria insuficiente** en cada tarjeta y **comprobación de espacio en disco** antes de empezar a descargar 18 GB.
- **La interfaz ya no duplica el catálogo.** Antes había dos tarjetas destacadas y cuatro de catálogo escritas a mano en el HTML, además de los datos en Python: dos listas que podían desincronizarse. Ahora el catálogo se declara una sola vez y la interfaz lo dibuja desde ahí, con filtros por uso y agrupación por familia.
- **Se elimina la dependencia de `llama-gguf-split.exe`.** El Coder 7B se descargaba en dos partes que había que unir; Qwen publica también el archivo completo, así que ahora se usa ese y esa instalación ya no puede fallar por un separador ausente.
- **Validación estricta del repositorio y del nombre de archivo** antes de construir la URL de descarga, y aviso claro (401) cuando un modelo requiere cuenta de HuggingFace.

### Otras mejoras

- **Selección de modelo más precisa**: vocabulario de programación ampliado (endpoint, migración, framework, excepción, commit…) y detección de código pegado (trazas de error, declaraciones sueltas). La interfaz explica en el aviso por qué cambió de modelo.
- **Mensajes de error de descarga en español** para 401, 403, 404, 429 y errores 5xx, en vez del críptico `404 Client Error: Not Found for url: …`.
- **Progreso de descarga suavizado**: antes se emitía una señal por cada bloque de 1 MB (unas 5000 señales en un GGUF de 5 GB). Ahora como mucho cada 250 ms.
- **Cadena de reintentos del motor** de la configuración ideal a la más conservadora: completa → sin `--flash-attn` → contexto reducido → solo CPU. Con espera a que el puerto quede libre entre intentos.
- **El motor se detiene al cerrar la aplicación** (antes podía quedar vivo ocupando RAM y VRAM).
- **Lista de pruebas ampliada de 51 a 319**, incluidas las de regresión de cada defecto corregido, pruebas estructurales que comparan el HTML con el JavaScript y el JavaScript con los *slots* de Python, `tests/markdown_check.js` para el renderizador de markdown, y dos pruebas de red opcionales que comprueban que **cada URL del catálogo responde 200 con el tamaño declarado** (actívalas con `MATEO_NETWORK_TESTS=1` antes de cada release).
- **`.gitignore`, `THIRD_PARTY_NOTICES.md` y `requirements-dev.txt`**, que no existían.
- **`build_windows.bat` ejecuta las pruebas antes de empaquetar**, avisa si `models\` o `runtime\` tienen archivos que se colarían en el instalador, y comprueba que el ejecutable responde.
- **Instalador actualizado**: versión correcta, `MinVersion` de Windows 10 1809, icono de desinstalación, textos en español y `OutputBaseFilename` con la versión.

## Estructura

```
core/       config, version, storage, engine, context, router, models, hardware,
            security, knowledge_index, project_tools, dev_agent, tools,
            diagnostics,
            diagnostics
services/   downloader (catálogo, HuggingFace, descargas), voice (TTS y dictado), websearch, export, backup, images (difusión local opcional)
ui/         webstudio.py (puente Qt) + web/ (index.html, app.js, style.css)
tests/      557 pruebas + 4 de integración + markdown_check.js
installer/  MATEO.iss (Inno Setup)
```

Los README de releases anteriores (`README_DEVELOPER_RC4.md`, `README_STUDIO_RC5.md`, `README_MODERN_RC6.md`) se conservan como historial.

## Crear ejecutable e instalador

1. Ejecuta `build_windows.bat` (instala dependencias de desarrollo, pasa las pruebas y compila).
2. El ejecutable aparecerá en `dist\MATEO`.
3. Abre `installer\MATEO.iss` con Inno Setup.
4. Compila `MATEO-Setup-1.4.0.exe`.
5. Firma el instalador y los ejecutables con tu certificado antes de distribuirlos.

## Estado de publicación

Esta es la **versión final del código fuente**, todavía no un instalador firmado. Antes de distribuirla completa `PUBLIC_RELEASE_CHECKLIST.md`, verifica las licencias vigentes de llama.cpp y de cada modelo (ver `THIRD_PARTY_NOTICES.md`), prueba en equipos Windows limpios y realiza una auditoría independiente.

## Próximamente (no incluido en esta build)

- **Voz personalizada**: el botón "Escuchar" usa SAPI5 en Windows (voces del sistema); no permite instalar voces nuevas ni cambiar idioma desde la interfaz.
- **Visión con modelos multimodales**: la interfaz adjunta imágenes y las pasa al contexto en formato OpenAI vision, pero el catálogo curado no incluye ningún modelo multimodal. Se puede instalar uno con el buscador de HuggingFace (por ejemplo un `mmproj` con su modelo principal); MATEO avisa de qué archivo es el proyector y cuál el modelo. Solo un modelo con capacidad de visión procesará las imágenes.
- **Verificación de hashes del modelo de difusión**: las 22 entradas del catálogo de texto ya declaran su SHA-256 y la descarga lo verifica; el modelo de imágenes (Stable Diffusion 1.5) aún no declara hash verificado y la descarga guarda el SHA-256 real en un `.sha256` para contrastarlo a mano.
- **Búsqueda semántica**: el conocimiento local usa FTS5 (palabra exacta). Preguntar por «el coche» no encuentra un documento que diga «automóvil». Requiere un modelo de embeddings y un almacén vectorial.
- **Voz de entrada**: MATEO lee en voz alta pero no escucha.
- **Generar archivos**: lee PDF, Word y Excel, pero no los produce.
