--[[
	MATEO · asistente local para Roblox Studio
	--------------------------------------------------------------------
	Este plugin conecta Studio con MATEO, que corre en tu equipo. Todo va
	por 127.0.0.1: no sale nada a internet y no hace falta cuenta.

	Qué hace:
	· Preguntas desde un panel dentro de Studio y ves la respuesta.
	· Si tienes un script seleccionado, MATEO lo lee como contexto: puede
	  explicártelo, corregirlo o ampliarlo.
	· El bloque de código de la respuesta se inserta en el script
	  seleccionado, con deshacer normal (Ctrl+Z).

	Antes de usarlo:
	1. MATEO abierto, con un modelo cargado.
	2. Ajustes → API local → «Publicar la API» activado.
	3. En Studio: Game Settings → Security → «Allow HTTP Requests».

	Instalación: copia este archivo en %LOCALAPPDATA%\Roblox\Plugins
	(o usa instalar_plugin_roblox.bat) y reinicia Studio.

	Sin anotaciones de tipo a propósito: así el archivo se puede validar con
	cualquier parser de Lua y sigue funcionando en Luau.
]]

local HttpService = game:GetService("HttpService")
local Selection = game:GetService("Selection")
local ChangeHistoryService = game:GetService("ChangeHistoryService")

local VERSION = "1.0"
local MAX_CONTEXTO = 6000
local SONDA = "/v1/models"

-- Paleta, alineada con la de la aplicación.
local C = {
	fondo = Color3.fromRGB(12, 15, 22),
	panel = Color3.fromRGB(22, 27, 38),
	panel2 = Color3.fromRGB(30, 36, 50),
	borde = Color3.fromRGB(58, 68, 90),
	texto = Color3.fromRGB(236, 241, 250),
	tenue = Color3.fromRGB(150, 162, 184),
	acento = Color3.fromRGB(124, 147, 255),
	ok = Color3.fromRGB(52, 211, 153),
	error = Color3.fromRGB(251, 113, 133),
}

local function ajuste(clave, porDefecto)
	local ok, valor = pcall(function()
		return plugin:GetSetting(clave)
	end)
	if ok and valor ~= nil and valor ~= "" then
		return valor
	end
	return porDefecto
end

local function guardar(clave, valor)
	pcall(function()
		plugin:SetSetting(clave, valor)
	end)
end

local config = {
	puerto = tonumber(ajuste("mateo_puerto", 8080)) or 8080,
	token = ajuste("mateo_token", ""),
}

-- ---------------------------------------------------------------- interfaz

local toolbar = plugin:CreateToolbar("MATEO")
local botonBarra = toolbar:CreateButton(
	"MATEO",
	"Asistente local (Ctrl+Alt+M)",
	"rbxassetid://0"
)
botonBarra.ClickableWhenViewportHidden = true

local info = DockWidgetPluginGuiInfo.new(
	Enum.InitialDockState.Right,
	false,
	false,
	400,
	560,
	340,
	420
)
local gui = plugin:CreateDockWidgetPluginGui("MATEOAsistente", info)
gui.Title = "MATEO · local"
gui.Name = "MATEOAsistente"

local raiz = Instance.new("Frame")
raiz.Size = UDim2.fromScale(1, 1)
raiz.BackgroundColor3 = C.fondo
raiz.BorderSizePixel = 0
raiz.Parent = gui

local margen = Instance.new("UIPadding")
margen.PaddingTop = UDim.new(0, 12)
margen.PaddingBottom = UDim.new(0, 12)
margen.PaddingLeft = UDim.new(0, 12)
margen.PaddingRight = UDim.new(0, 12)
margen.Parent = raiz

local columna = Instance.new("UIListLayout")
columna.FillDirection = Enum.FillDirection.Vertical
columna.SortOrder = Enum.SortOrder.LayoutOrder
columna.Padding = UDim.new(0, 8)
columna.Parent = raiz

local function etiqueta(texto, alto, color, negrita)
	local t = Instance.new("TextLabel")
	t.Size = UDim2.new(1, 0, 0, alto)
	t.BackgroundTransparency = 1
	t.Font = negrita and Enum.Font.GothamBold or Enum.Font.Gotham
	t.Text = texto
	t.TextColor3 = color or C.texto
	t.TextSize = 13
	t.TextXAlignment = Enum.TextXAlignment.Left
	t.TextWrapped = true
	t.LayoutOrder = #raiz:GetChildren()
	t.Parent = raiz
	return t
end

-- Cabecera: nombre, estado y versión.
local cabecera = Instance.new("Frame")
cabecera.Size = UDim2.new(1, 0, 0, 34)
cabecera.BackgroundTransparency = 1
cabecera.LayoutOrder = 1
cabecera.Parent = raiz

local titulo = Instance.new("TextLabel")
titulo.Size = UDim2.new(1, -70, 1, 0)
titulo.BackgroundTransparency = 1
titulo.Font = Enum.Font.GothamBold
titulo.Text = "MATEO"
titulo.TextColor3 = C.texto
titulo.TextSize = 16
titulo.TextXAlignment = Enum.TextXAlignment.Left
titulo.Parent = cabecera

local estado = Instance.new("TextLabel")
estado.Size = UDim2.new(0, 64, 1, 0)
estado.Position = UDim2.new(1, -64, 0, 0)
estado.BackgroundTransparency = 1
estado.Font = Enum.Font.Gotham
estado.Text = "sin probar"
estado.TextColor3 = C.tenue
estado.TextSize = 11
estado.TextXAlignment = Enum.TextXAlignment.Right
estado.Parent = cabecera

-- Pregunta.
local pregunta = Instance.new("TextBox")
pregunta.Size = UDim2.new(1, 0, 0, 78)
pregunta.BackgroundColor3 = C.panel
pregunta.BorderSizePixel = 0
pregunta.Font = Enum.Font.Gotham
pregunta.Text = ""
pregunta.PlaceholderText = "¿Qué quieres hacer? Ej: haz que esta parte gire al tocarla"
pregunta.PlaceholderColor3 = C.tenue
pregunta.TextColor3 = C.texto
pregunta.TextSize = 13
pregunta.TextWrapped = true
pregunta.TextXAlignment = Enum.TextXAlignment.Left
pregunta.TextYAlignment = Enum.TextYAlignment.Top
pregunta.MultiLine = true
pregunta.ClearTextOnFocus = false
pregunta.LayoutOrder = 2
pregunta.Parent = raiz

local redondeoPregunta = Instance.new("UICorner")
redondeoPregunta.CornerRadius = UDim.new(0, 10)
redondeoPregunta.Parent = pregunta

local rellenoPregunta = Instance.new("UIPadding")
rellenoPregunta.PaddingTop = UDim.new(0, 8)
rellenoPregunta.PaddingBottom = UDim.new(0, 8)
rellenoPregunta.PaddingLeft = UDim.new(0, 10)
rellenoPregunta.PaddingRight = UDim.new(0, 10)
rellenoPregunta.Parent = pregunta

-- Fila de acciones principales.
local filaAcciones = Instance.new("Frame")
filaAcciones.Size = UDim2.new(1, 0, 0, 34)
filaAcciones.BackgroundTransparency = 1
filaAcciones.LayoutOrder = 3
filaAcciones.Parent = raiz

local layoutFila = Instance.new("UIListLayout")
layoutFila.FillDirection = Enum.FillDirection.Horizontal
layoutFila.SortOrder = Enum.SortOrder.LayoutOrder
layoutFila.Padding = UDim.new(0, 8)
layoutFila.Parent = filaAcciones

local function boton(texto, ancho, primario, padre)
	local b = Instance.new("TextButton")
	b.Size = UDim2.new(ancho, -8, 1, 0)
	b.BackgroundColor3 = primario and C.acento or C.panel2
	b.BorderSizePixel = 0
	b.AutoButtonColor = true
	b.Font = Enum.Font.GothamMedium
	b.Text = texto
	b.TextColor3 = primario and Color3.fromRGB(10, 15, 30) or C.texto
	b.TextSize = 12
	b.LayoutOrder = #padre:GetChildren()
	b.Parent = padre
	local r = Instance.new("UICorner")
	r.CornerRadius = UDim.new(0, 9)
	r.Parent = b
	return b
end

local botonPreguntar = boton("Preguntar", 0.62, true, filaAcciones)
local botonDetener = boton("Detener", 0.38, false, filaAcciones)
botonDetener.Visible = false

-- Respuesta.
local marcoRespuesta = Instance.new("Frame")
marcoRespuesta.Size = UDim2.new(1, 0, 1, -230)
marcoRespuesta.BackgroundColor3 = C.panel
marcoRespuesta.BorderSizePixel = 0
marcoRespuesta.LayoutOrder = 4
marcoRespuesta.Parent = raiz

local redondeoRespuesta = Instance.new("UICorner")
redondeoRespuesta.CornerRadius = UDim.new(0, 10)
redondeoRespuesta.Parent = marcoRespuesta

local scroll = Instance.new("ScrollingFrame")
scroll.Size = UDim2.fromScale(1, 1)
scroll.BackgroundTransparency = 1
scroll.BorderSizePixel = 0
scroll.ScrollBarThickness = 5
scroll.ScrollBarImageColor3 = C.borde
scroll.CanvasSize = UDim2.new(0, 0, 0, 0)
scroll.AutomaticCanvasSize = Enum.AutomaticSize.Y
scroll.Parent = marcoRespuesta

local rellenoScroll = Instance.new("UIPadding")
rellenoScroll.PaddingTop = UDim.new(0, 10)
rellenoScroll.PaddingBottom = UDim.new(0, 10)
rellenoScroll.PaddingLeft = UDim.new(0, 10)
rellenoScroll.PaddingRight = UDim.new(0, 10)
rellenoScroll.Parent = scroll

local respuesta = Instance.new("TextLabel")
respuesta.Size = UDim2.new(1, 0, 0, 0)
respuesta.AutomaticSize = Enum.AutomaticSize.Y
respuesta.BackgroundTransparency = 1
respuesta.Font = Enum.Font.Gotham
respuesta.Text = "Listo. Escribe arriba y pulsa Preguntar.\n\nSi tienes un script seleccionado, MATEO lo verá y podrá trabajar sobre él."
respuesta.TextColor3 = C.tenue
respuesta.TextSize = 13
respuesta.TextWrapped = true
respuesta.TextXAlignment = Enum.TextXAlignment.Left
respuesta.TextYAlignment = Enum.TextYAlignment.Top
respuesta.Parent = scroll

-- Fila de acciones sobre la respuesta.
local filaRespuesta = Instance.new("Frame")
filaRespuesta.Size = UDim2.new(1, 0, 0, 30)
filaRespuesta.BackgroundTransparency = 1
filaRespuesta.LayoutOrder = 5
filaRespuesta.Parent = raiz

local layoutRespuesta = Instance.new("UIListLayout")
layoutRespuesta.FillDirection = Enum.FillDirection.Horizontal
layoutRespuesta.SortOrder = Enum.SortOrder.LayoutOrder
layoutRespuesta.Padding = UDim.new(0, 6)
layoutRespuesta.Parent = filaRespuesta

local botonInsertar = boton("Insertar código", 0.42, false, filaRespuesta)
local botonCopiar = boton("Copiar", 0.29, false, filaRespuesta)
local botonLimpiar = boton("Limpiar", 0.29, false, filaRespuesta)
botonInsertar.Visible = false

-- Ajustes plegables: puerto y token.
local botonAjustes = boton("Conexión", 1, false, (function()
	local f = Instance.new("Frame")
	f.Size = UDim2.new(1, 0, 0, 26)
	f.BackgroundTransparency = 1
	f.LayoutOrder = 6
	f.Parent = raiz
	local l = Instance.new("UIListLayout")
	l.FillDirection = Enum.FillDirection.Horizontal
	l.Parent = f
	return f
end)())

local panelAjustes = Instance.new("Frame")
panelAjustes.Size = UDim2.new(1, 0, 0, 62)
panelAjustes.BackgroundColor3 = C.panel2
panelAjustes.BorderSizePixel = 0
panelAjustes.Visible = false
panelAjustes.LayoutOrder = 7
panelAjustes.Parent = raiz

local redondeoAjustes = Instance.new("UICorner")
redondeoAjustes.CornerRadius = UDim.new(0, 9)
redondeoAjustes.Parent = panelAjustes

local function campo(padre, posicion, ancho, marcador, valor)
	local c = Instance.new("TextBox")
	c.Size = UDim2.new(ancho, 0, 0, 26)
	c.Position = posicion
	c.BackgroundColor3 = C.fondo
	c.BorderSizePixel = 0
	c.Font = Enum.Font.Code
	c.Text = valor
	c.PlaceholderText = marcador
	c.PlaceholderColor3 = C.tenue
	c.TextColor3 = C.texto
	c.TextSize = 12
	c.TextXAlignment = Enum.TextXAlignment.Left
	c.ClearTextOnFocus = false
	c.Parent = padre
	local r = Instance.new("UICorner")
	r.CornerRadius = UDim.new(0, 7)
	r.Parent = c
	local p = Instance.new("UIPadding")
	p.PaddingLeft = UDim.new(0, 8)
	p.PaddingRight = UDim.new(0, 8)
	p.Parent = c
	return c
end

local campoPuerto = campo(panelAjustes, UDim2.new(0, 8, 0, 6), 0.28, "8080", tostring(config.puerto))
local campoToken = campo(panelAjustes, UDim2.new(0.30, 8, 0, 6), 0.66, "token (si lo tiene)", config.token)

local ayuda = Instance.new("TextLabel")
ayuda.Size = UDim2.new(1, -16, 0, 22)
ayuda.Position = UDim2.new(0, 8, 0, 36)
ayuda.BackgroundTransparency = 1
ayuda.Font = Enum.Font.Gotham
ayuda.Text = "Ajustes → API local debe estar activada en MATEO."
ayuda.TextColor3 = C.tenue
ayuda.TextSize = 10
ayuda.TextXAlignment = Enum.TextXAlignment.Left
ayuda.Parent = panelAjustes

botonAjustes.MouseButton1Click:Connect(function()
	panelAjustes.Visible = not panelAjustes.Visible
end)

-- ---------------------------------------------------------------- lógica

local pidiendo = false

local function pintarEstado(texto, color)
	estado.Text = texto
	estado.TextColor3 = color or C.tenue
end

local function direccion(ruta)
	return string.format("http://127.0.0.1:%d%s", config.puerto, ruta)
end

local function cabeceras()
	local h = { ["Content-Type"] = "application/json" }
	if config.token ~= "" then
		h["Authorization"] = "Bearer " .. config.token
	end
	return h
end

-- Guion del sistema: el mismo espíritu que el perfil «Roblox» de MATEO, pero
-- aquí va aparte porque el plugin habla con la API directamente y no pasa por
-- el perfil de la aplicación.
local GUION = table.concat({
	"Eres MATEO dentro de Roblox Studio. Escribes Luau, no Lua 5.1.",
	"Reglas:",
	"- Devuelve el código completo del script, no fragmentos sueltos, en un bloque ```lua.",
	"- Usa task.wait, task.spawn y task.defer en lugar de wait, spawn y delay.",
	"- Separa cliente y servidor: LocalScript en StarterPlayerScripts o StarterGui; Script en ServerScriptService.",
	"- Nunca confíes en el cliente: valida en el servidor lo que llega por RemoteEvent.",
	"- Usa game:GetService(\"Nombre\") para los servicios.",
	"- Asigna Parent al final al crear instancias, por rendimiento.",
	"- Si algo no se puede hacer con la API pública de Roblox, dilo en vez de inventarlo.",
	"Explica en dos o tres frases qué hace el script y dónde va. Nada de relleno.",
}, "\n")

local function scriptSeleccionado()
	local seleccion = Selection:Get()
	for _, objeto in ipairs(seleccion) do
		if objeto:IsA("LuaSourceContainer") then
			return objeto
		end
	end
	return nil
end

local function contextoDelScript()
	local objetivo = scriptSeleccionado()
	if not objetivo then
		return nil, nil
	end
	local ok, codigo = pcall(function()
		return objetivo.Source
	end)
	if not ok or type(codigo) ~= "string" or codigo == "" then
		return objetivo, nil
	end
	if #codigo > MAX_CONTEXTO then
		codigo = string.sub(codigo, 1, MAX_CONTEXTO) .. "\n-- (recortado)"
	end
	return objetivo, codigo
end

-- Extrae el primer bloque ```lua ... ``` de la respuesta.
local function extraerCodigo(texto)
	local inicio = string.find(texto, "```lua")
	if not inicio then
		inicio = string.find(texto, "```")
	end
	if not inicio then
		return nil
	end
	local desde = string.find(texto, "\n", inicio, true)
	if not desde then
		return nil
	end
	local cierre = string.find(texto, "```", desde + 1, true)
	if not cierre then
		return nil
	end
	local codigo = string.sub(texto, desde + 1, cierre - 1)
	codigo = string.gsub(codigo, "^%s*\n", "")
	return codigo
end

local ultimoCodigo = nil

local function preguntar()
	if pidiendo then
		return
	end
	local texto = pregunta.Text
	if texto == nil or string.gsub(texto, "%s", "") == "" then
		pintarEstado("escribe algo", C.error)
		return
	end

	if not HttpService.HttpEnabled then
		respuesta.Text = "Roblox tiene las peticiones HTTP desactivadas.\n\nActívalas en Game Settings → Security → «Allow HTTP Requests» y vuelve a intentarlo."
		respuesta.TextColor3 = C.error
		pintarEstado("HTTP off", C.error)
		return
	end

	pidiendo = true
	botonPreguntar.Visible = false
	botonDetener.Visible = true
	pintarEstado("pensando…", C.acento)
	respuesta.Text = "Consultando a MATEO…"
	respuesta.TextColor3 = C.tenue
	botonInsertar.Visible = false

	task.spawn(function()
		local objetivo, codigo = contextoDelScript()

		local mensajes = { { role = "system", content = GUION } }
		if codigo then
			table.insert(mensajes, {
				role = "system",
				content = string.format(
					"El usuario tiene seleccionado un %s llamado «%s». Este es su código actual:\n```lua\n%s\n```",
					objetivo.ClassName,
					objetivo.Name,
					codigo
				),
			})
		end
		table.insert(mensajes, { role = "user", content = texto })

		local cuerpo = HttpService:JSONEncode({
			model = "mateo",
			messages = mensajes,
			temperature = 0.25,
			max_tokens = 1400,
			stream = false,
		})

		local ok, resultado = pcall(function()
			return HttpService:RequestAsync({
				Url = direccion("/v1/chat/completions"),
				Method = "POST",
				Headers = cabeceras(),
				Body = cuerpo,
			})
		end)

		pidiendo = false
		botonPreguntar.Visible = true
		botonDetener.Visible = false

		if not ok or type(resultado) ~= "table" then
			respuesta.Text = table.concat({
				"No se pudo conectar con MATEO en " .. direccion(""),
				"",
				"Comprueba tres cosas:",
				"1. MATEO está abierto y con un modelo cargado.",
				"2. Ajustes → API local → «Publicar la API» está activada.",
				"3. El puerto de aquí coincide con el de MATEO.",
			}, "\n")
			respuesta.TextColor3 = C.error
			pintarEstado("sin conexión", C.error)
			return
		end

		if resultado.StatusCode == 401 then
			respuesta.Text = "MATEO rechazó la petición: el token no coincide.\n\nCópialo de Ajustes → API local → Copiar clave y pégalo en «Conexión»."
			respuesta.TextColor3 = C.error
			pintarEstado("token", C.error)
			return
		end

		if not resultado.Success then
			respuesta.Text = string.format(
				"MATEO respondió %d %s.\n\n%s",
				resultado.StatusCode or 0,
				resultado.StatusMessage or "",
				string.sub(tostring(resultado.Body or ""), 1, 400)
			)
			respuesta.TextColor3 = C.error
			pintarEstado("error " .. tostring(resultado.StatusCode), C.error)
			return
		end

		local okJson, datos = pcall(function()
			return HttpService:JSONDecode(resultado.Body)
		end)

		if not okJson or type(datos) ~= "table" then
			respuesta.Text = "La respuesta no era JSON válido:\n\n" .. string.sub(tostring(resultado.Body), 1, 500)
			respuesta.TextColor3 = C.error
			pintarEstado("respuesta rara", C.error)
			return
		end

		local contenido = nil
		if datos.choices and datos.choices[1] and datos.choices[1].message then
			contenido = datos.choices[1].message.content
		elseif datos.content then
			contenido = datos.content
		end

		if type(contenido) ~= "string" or contenido == "" then
			respuesta.Text = "MATEO respondió sin texto."
			respuesta.TextColor3 = C.error
			pintarEstado("vacío", C.error)
			return
		end

		respuesta.Text = contenido
		respuesta.TextColor3 = C.texto
		ultimoCodigo = extraerCodigo(contenido)
		botonInsertar.Visible = ultimoCodigo ~= nil and objetivo ~= nil
		pintarEstado("listo", C.ok)
	end)
end

-- ---------------------------------------------------------------- acciones

botonPreguntar.MouseButton1Click:Connect(preguntar)

botonDetener.MouseButton1Click:Connect(function()
	-- La petición no se puede cancelar desde Luau; se libera la interfaz para
	-- que el usuario pueda volver a preguntar.
	pidiendo = false
	botonPreguntar.Visible = true
	botonDetener.Visible = false
	pintarEstado("cancelado", C.tenue)
end)

botonCopiar.MouseButton1Click:Connect(function()
	if not clipboard then
		pintarEstado("sin portapapeles", C.error)
		return
	end
	local ok = pcall(function()
		clipboard.set(respuesta.Text)
	end)
	pintarEstado(ok and "copiado" or "no se pudo", ok and C.ok or C.error)
end)

botonLimpiar.MouseButton1Click:Connect(function()
	respuesta.Text = "Listo. Escribe arriba y pulsa Preguntar."
	respuesta.TextColor3 = C.tenue
	pregunta.Text = ""
	ultimoCodigo = nil
	botonInsertar.Visible = false
	pintarEstado("listo", C.tenue)
end)

botonInsertar.MouseButton1Click:Connect(function()
	local objetivo = scriptSeleccionado()
	if not objetivo then
		pintarEstado("selecciona un script", C.error)
		return
	end
	if not ultimoCodigo then
		pintarEstado("no hay código", C.error)
		return
	end

	-- `TryBeginRecording` es reciente: en versiones antiguas de Studio no
	-- existe. Se intenta y, si no está, se escribe igual sin registrar el
	-- cambio. Perder el deshacer es molesto; no poder insertar, inútil.
	local okGrabacion, grabacion = pcall(function()
		return ChangeHistoryService:TryBeginRecording("MATEO insertar código")
	end)

	local ok, error = pcall(function()
		objetivo.Source = ultimoCodigo
	end)

	if okGrabacion and grabacion then
		pcall(function()
			ChangeHistoryService:FinishRecording(
				grabacion,
				ok and Enum.FinishRecordingOperation.Commit or Enum.FinishRecordingOperation.Cancel
			)
		end)
	end

	if ok then
		pintarEstado("insertado", C.ok)
	else
		respuesta.Text = "No se pudo escribir en el script:\n\n" .. tostring(error)
		respuesta.TextColor3 = C.error
		pintarEstado("error", C.error)
	end
end)

-- Guardar la conexión al escribir.
campoPuerto.FocusLost:Connect(function()
	local valor = tonumber(campoPuerto.Text)
	if valor and valor >= 1024 and valor <= 65535 then
		config.puerto = valor
		guardar("mateo_puerto", valor)
		pintarEstado("puerto " .. valor, C.tenue)
	else
		campoPuerto.Text = tostring(config.puerto)
		pintarEstado("puerto inválido", C.error)
	end
end)

campoToken.FocusLost:Connect(function()
	config.token = campoToken.Text
	guardar("mateo_token", config.token)
	pintarEstado(config.token ~= "" and "token guardado" or "sin token", C.tenue)
end)

-- Ctrl+Enter para preguntar desde la caja de texto.
-- La conexión va fuera de `Focused`: dentro se añadía una nueva cada vez que
-- la caja ganaba el foco, y a la décima vez enviaba diez peticiones.
pregunta.InputBegan:Connect(function(entrada)
	if entrada.KeyCode ~= Enum.KeyCode.Return then
		return
	end
	if entrada.UserInputType ~= Enum.UserInputType.Keyboard then
		return
	end
	local teclado = game:GetService("UserInputService")
	if teclado:IsKeyDown(Enum.KeyCode.LeftControl) or teclado:IsKeyDown(Enum.KeyCode.RightControl) then
		preguntar()
	end
end)

-- ---------------------------------------------------------------- arranque

local function comprobarConexion()
	pintarEstado("conectando…", C.tenue)
	task.spawn(function()
		local ok, resultado = pcall(function()
			return HttpService:RequestAsync({
				Url = direccion(SONDA),
				Method = "GET",
				Headers = cabeceras(),
			})
		end)
		if ok and resultado.Success then
			pintarEstado("conectado", C.ok)
		elseif ok and resultado.StatusCode == 401 then
			pintarEstado("token", C.error)
		else
			pintarEstado("sin conexión", C.error)
		end
	end)
end

botonBarra.Click:Connect(function()
	gui.Enabled = not gui.Enabled
	if gui.Enabled then
		comprobarConexion()
	end
end)

plugin.Unloading:Connect(function()
	gui.Enabled = false
end)

-- Al abrir el plugin se comprueba la conexión sola, para que el estado no sea
-- una incógnita hasta que el usuario pulse algo.
gui.Enabled = true
comprobarConexion()

print(string.format("MATEO para Roblox Studio %s · puerto %d", VERSION, config.puerto))
