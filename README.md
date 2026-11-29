<p>
  <img src="src/idat_sync/ui/icon.png" alt="idat-sync" width="64" />
</p>

# idat-sync

[![Build Windows](https://img.shields.io/github/actions/workflow/status/tony-97/idat-sync/build_and_deploy.yml?label=Windows&logo=windows&logoColor=white)](https://github.com/tony-97/idat-sync/actions/workflows/build_and_deploy.yml)
[![Build Linux](https://img.shields.io/github/actions/workflow/status/tony-97/idat-sync/build_and_deploy.yml?label=Linux&logo=linux&logoColor=white)](https://github.com/tony-97/idat-sync/actions/workflows/build_and_deploy.yml)
[![Build macOS](https://img.shields.io/github/actions/workflow/status/tony-97/idat-sync/build_and_deploy.yml?label=macOS&logo=apple&logoColor=white)](https://github.com/tony-97/idat-sync/actions/workflows/build_and_deploy.yml)
[![Build Android](https://img.shields.io/github/actions/workflow/status/tony-97/idat-sync/build_and_deploy.yml?label=Android&logo=android&logoColor=white)](https://github.com/tony-97/idat-sync/actions/workflows/build_and_deploy.yml)
[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/tony-97/idat-sync/blob/main/colab.ipynb)

[![Latest Release](https://img.shields.io/github/v/release/tony-97/idat-sync?label=Release&logo=github)](https://github.com/tony-97/idat-sync/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/tony-97/idat-sync/total?label=Downloads&logo=github)](https://github.com/tony-97/idat-sync/releases)
[![License: MIT](https://img.shields.io/github/license/tony-97/idat-sync?label=License)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)

Baja y ordena en carpetas locales todo el material de tus cursos de IDAT (Moodle, SharePoint y OneDrive) junto con las grabaciones de clase, para no tener que abrir veinte pestañas cada semana ni buscar archivos sueltos.

![Pantalla principal de idat-sync](screenshots/sync_progress.png)

## Qué hace

- Descarga los archivos de Moodle y SharePoint/OneDrive respetando la estructura de cada curso, sus secciones, tareas y avisos (estos últimos se guardan en HTML).
- Baja las grabaciones de clase mientras sigan disponibles y las deja en la carpeta `Grabaciones` del curso.
- Si vuelves a sincronizar, salta lo que ya tienes al día y solo descarga lo nuevo o modificado.
- Te deja elegir el ciclo actual, otros ciclos o cursos puntuales, ver el progreso archivo por archivo y abrir lo descargado desde la app.
- Recuerda tu sesión, carpeta de destino, tema (claro/oscuro) e idioma (español/inglés).

## Descargar

Baja la última versión desde [GitHub Releases](https://github.com/tony-97/idat-sync/releases/latest):

| Plataforma | Archivo | Notas |
| ---------- | ------- | ----- |
| **Windows** | [`idat_sync-Windows.exe`](https://github.com/tony-97/idat-sync/releases/latest/download/idat_sync-Windows.exe) | Portable, no necesita instalación |
| **Linux** | [`idat_sync-Linux`](https://github.com/tony-97/idat-sync/releases/latest/download/idat_sync-Linux) | Dale permisos antes de abrirlo (`chmod +x`) |
| **macOS** | [`idat_sync-macOS.dmg`](https://github.com/tony-97/idat-sync/releases/latest/download/idat_sync-macOS.dmg) | Sin firmar, mira la nota de abajo |
| **Android** | Archivo `.apk` en [Releases](https://github.com/tony-97/idat-sync/releases/latest) | Android 7+ (`arm64-v8a`), guarda en `Download/idat-sync` |

### Nota para macOS

Como la app no está firmada con cuenta de Apple Developer, macOS la bloquea al abrirla. Monta el `.dmg`, arrastra `idat_sync.app` a **Aplicaciones** y quítale la cuarentena desde la Terminal:

```shell
xattr -cr /Applications/idat_sync.app
```

Después ya debería abrir normal desde Aplicaciones.

## Cómo usar

1. Abre la app (o ejecuta `idat_sync` si la instalaste con `pip`).
2. Inicia sesión con tu código de alumno o correo institucional y tu contraseña. Si tu cuenta tiene verificación en dos pasos, te pedirá el código de 6 dígitos.
3. Elige la carpeta donde quieres guardar tus cursos (en Android usa `Download/idat-sync`).
4. Marca los cursos que quieras bajar (por defecto selecciona los del ciclo actual) y pulsa **Sincronizar**.

<p align="center">
  <img src="screenshots/login.png" alt="Inicio de sesión" width="360" />
  <img src="screenshots/mfa.png" alt="Verificación en dos pasos" width="360" />
</p>

Cuando tu sesión expire con el tiempo, la app te avisa para volver a entrar sin perder tu configuración ni los archivos que ya bajaste.

## Google Colab, Drive y NotebookLM

Si prefieres no instalar nada en tu PC, o quieres armar un cuaderno en [NotebookLM](https://notebooklm.google.com/) con todo el material de un curso, abre [`colab.ipynb`](colab.ipynb) desde el botón *Open In Colab* de arriba.

El notebook descarga el curso que elijas a `drive/MyDrive/sync/`, convierte los `.html` a PDF y extrae el audio en MP3 de las grabaciones. Al terminar imprime dos bloques de enlaces de Google Drive:

- `Recordings`: los MP3 de las clases, para bajarlos y subirlos a NotebookLM.
- `Links`: los PDF y demás documentos del curso, listos para importar directo desde Drive.

Solo ejecuta las celdas en orden: la primera instala dependencias, la segunda conecta tu Google Drive y muestra el formulario de login/2FA, y la tercera te deja escoger el curso y sincronizarlo.

> Ojo: como Colab corre desde IPs de datacenter, a veces Microsoft bloquea el inicio de sesión temporalmente. Si te pasa, intenta de nuevo un rato después.

## Cómo quedan las carpetas

![Lista de cursos](screenshots/result_folder.png)

![Estructura de un curso](screenshots/result_folder2.png) ![Detalle de evaluaciones y bibliografía](screenshots/result_folder3.png)

## Instalar desde código fuente

Necesitas Python 3.12+ y [ffmpeg](https://www.ffmpeg.org/) en tu `PATH` (se usa para descargar las grabaciones).

En Windows o macOS:

```shell
pip install git+https://github.com/tony-97/idat-sync
```

En Linux (Debian/Ubuntu) hacen falta las librerías de WebKitGTK y el extra `linux`:

```shell
sudo apt install python3-gi gir1.2-webkit2-4.1 libgirepository1.0-dev libcairo2-dev
pip install "idat-sync[linux] @ git+https://github.com/tony-97/idat-sync"
```

Una vez instalado, ábrelo con:

```shell
idat_sync
```

## TODO

- [ ] Exportar los contenidos HTML a PDF desde la app (por ahora solo lo hace el notebook de Colab).
