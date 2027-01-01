# Diseño de Basyo

Todo valor visual (color, fuente, tamaño, radio, tiempo) vive en `frontend/site/static/tokens.css`, con tema oscuro y claro. Un
color escrito fuera de ahí es un error; los nombres viejos (`--green`, `--bg-card`…) son alias para `style.css` y `app.js`.

## Identidad
- **Verde de marca** (`--brand`): la acción principal y la sección activa. Una sola acción principal por pantalla.
- **La regla del rango** es el elemento propio: dónde está el precio entre los dos bordes del pool y dónde está el stop. Aparece en
  cada posición y, interactiva, en la portada.
- **Letras:** Schibsted Grotesk para texto, Spline Sans Mono para cifras.

## Reglas
1. Las cifras van en es-CO, monoespaciadas, con unidad y signo. Sin dato se escribe «Sin dato», nunca 0.
2. El estado se lee en texto; el color solo acompaña. `--good` y `--bad` son para ganancia, pérdida y estado, no para series.
3. Series: Funding `--s-funding`, Yield `--s-yield`, papel `--s-paper`. El color sigue al módulo, no a la posición en la lista.
4. Gráficos: línea de 2 px, un solo eje, lectura con puntero y con flechas del teclado.
5. Mínimo 12 px de texto, 40 px en botones principales y contraste AA (4,5:1) en ambos temas.
6. Movimiento solo para cambio de estado (120 o 200 ms) y nunca `transition: all`. Las cifras cambian de golpe.
7. Todo lo que toca dinero muestra antes monto, costo y qué va a pasar. Pasar a dinero real exige escribir ACTIVAR.
8. Lo simulado se rotula «papel» o «simulado». No se muestran rendimientos anuales con menos de 7 días ni como promesa.
9. Cada pantalla tiene sus estados de carga, vacío y error con salida. Diálogos con `<dialog>`.

## Archivos
| Archivo | Qué es |
|---|---|
| `tokens.css` | Valores y temas |
| `hub.css`, `hub.js` | Marco, rutas `#módulo/sección`, formato, gráfico, diálogos e Inicio |
| `yield.js` | Módulo Yield |
| `style.css`, `app.js` | Módulo Funding y Cuenta |
| `landing.html`, `landing.css`, `landing.js` | Portada y acceso |
