# Como conseguir tus reels guardados de Instagram

🌐 [English](EXPORT_GUIDE.md) · **Español**

Reels Extractor parte de un **export de tus datos de Instagram**: Instagram te prepara un archivo con tus guardados y tus mensajes, y de ahi sacamos los enlaces de los reels. Es oficial, gratuito y no necesita contrasena en esta herramienta.

> Los nombres de los menus cambian de vez en cuando. Si no coinciden exactamente, busca los equivalentes.

## 1. Pedir el export

1. En Instagram (web o app) ve a **Configuracion > Centro de cuentas** (Accounts Center).
2. **Tu informacion y permisos > Descargar tu informacion** > **Descargar o transferir informacion**.
3. Elige tu perfil de Instagram y pulsa **Parte de tu informacion**.
4. Marca:
   - **Guardado** (Saved), dentro de "Tu actividad en Instagram": son tus reels guardados.
   - **Mensajes** (Messages), solo si quieres tambien los reels que te mandan por chat.
5. **Exportar al dispositivo**. En las opciones elige:
   - **Formato: JSON** (tambien vale HTML, pero JSON es mas fiable).
   - **Rango de fechas: todo el tiempo**.
6. Confirma. Instagram te avisa por correo cuando esta listo (de minutos a unas horas). Descarga el `.zip`.

## 2. Importarlo

No hace falta descomprimir: pasa el `.zip` tal cual.

```
.venv\Scripts\python reels.py import "C:\ruta\a\instagram-tuusuario-2026-12-10.zip"
```

(En Mac/Linux: `.venv/bin/python reels.py import ruta.zip`.)

Veras algo como `Enlaces unicos encontrados: 600 | nuevos: 600`. Si dice que no encontro ningun enlace, revisa que marcaste **Guardado** y/o **Mensajes** y que el formato es JSON o HTML.

Opciones utiles:

- Ver que chats tienes y cuantos enlaces hay en cada uno: `reels.py import export.zip --list-chats`
- Importar solo un chat: `reels.py import export.zip --chat "nombre del chat"`

### Sin export: una lista de enlaces

Si solo tienes unos cuantos reels, escribe los enlaces en un `links.txt` (uno por linea) y usa `reels.py import links.txt`, o anade uno suelto: `reels.py add <enlace>`.

## 3. Bajar y transcribir

```
.venv\Scripts\python reels.py auto
```

`auto` baja **solo el audio** de cada reel, con pausas, y lo transcribe en tu PC. Si Instagram bloquea, espera y reintenta solo; tiene un tope de 150 descargas cada 24 horas. Puedes dejarlo en segundo plano; para pararlo crea un archivo `datos\auto.stop`.

**Importante:**
- No uses tu cuenta ni una VPN para saltarte los bloqueos: es la forma de que te limiten la cuenta. Si te bloquea, espera unas horas o cambia de red (datos del movil).
- Con miles de reels tarda dias. Tu PC debe estar encendido; no lo ejecutes en dos PCs a la vez.

## 4. Verlo

```
.venv\Scripts\python reels.py serve
```

Se abre la interfaz en <http://localhost:8765>. Para que cada reel tenga su ficha (resumen util), usa Claude Code en esta carpeta y escribe `/fichas` (ver `FICHAS.md`).
