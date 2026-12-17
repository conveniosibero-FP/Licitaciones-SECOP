'use strict';
const vista = document.getElementById('vista'), aviso = document.getElementById('aviso');
const RESULTADO = {cumple: 'Cumple', no_cumple: 'No cumple', verificar: 'Por verificar', parcial: 'Cumple lo ingresado', sin_requisitos: 'Sin requisitos'};

// Todo texto entra como nodo de texto: nada de lo que llega del SECOP se interpreta como HTML.
function h(tag, props, ...hijos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (['value', 'checked', 'disabled', 'hidden', 'selected'].includes(k)) e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...limpios(hijos));
  return e;
}
const limpios = l => l.flat(3).filter(x => x != null && x !== false && x !== '');
const mostrar = (...nodos) => vista.replaceChildren(...limpios(nodos));

const nf = (n, d = 2) => n == null ? '—' : Number(n).toLocaleString('es-CO', {maximumFractionDigits: d, useGrouping: 'always'});
const pesos = n => n ? '$' + nf(n, 0) : 'Sin valor publicado';
const smm = n => n == null ? '—' : nf(n) + ' SMMLV';
const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
function fecha(iso, hora) {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  const t = `${+d} ${MESES[m - 1]} ${a}`;
  if (!hora) return t;
  const hh = +iso.slice(11, 13);
  return `${t}, ${hh % 12 || 12}:${iso.slice(14, 16)} ${hh < 12 ? 'a. m.' : 'p. m.'}`;
}

function avisar(texto, tipo) {
  aviso.textContent = texto || '';
  aviso.className = tipo || '';
  aviso.hidden = !texto;
  if (tipo === 'error') aviso.scrollIntoView({block: 'nearest'});
}
async function api(ruta, cuerpo) {
  let r;
  try {
    r = await fetch('/api/' + ruta, cuerpo === undefined ? {} : {method: 'POST', body: cuerpo instanceof Blob ? cuerpo : JSON.stringify(cuerpo)});
  } catch { throw new Error('No hay conexión con el aplicativo. Revisa que la ventana de inicio siga abierta.'); }
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || 'Ocurrió un error.');
  return d;
}
async function ocupado(boton, texto, tarea) {
  const antes = boton.textContent;
  boton.disabled = true; boton.textContent = texto; avisar('');
  try { await tarea(); } catch (e) { avisar(e.message, 'error'); }
  finally { boton.disabled = false; boton.textContent = antes; }
}

// ---- números en formato colombiano ----
// En 'razon' un punto único es decimal (0.65). En los demás, los grupos de tres tras un punto son miles.
function leerNumero(texto, tipo, nombre) {
  let t = texto.trim().replace(/[$\s]/g, '');
  if (!t) return null;
  const pct = t.endsWith('%');
  if (pct) t = t.slice(0, -1);
  const miles = /^-?\d{1,3}(\.\d{3})+$/.test(t);
  if (/^-?\d{1,3}(\.\d{3})*,\d+$/.test(t)) t = t.replace(/\./g, '').replace(',', '.');
  else if (miles && (tipo !== 'razon' || t.split('.').length > 2)) t = t.replace(/\./g, '');
  else t = t.replace(/^(-?\d+),(\d+)$/, '$1.$2');
  if (!/^-?\d+(\.\d+)?$/.test(t)) throw new Error(`Revisa el número en «${nombre}».`);
  return pct && tipo === 'razon' ? Number(t) / 100 : Number(t);
}
function campoNumero(nombre, valor, {tipo = 'razon', ayuda, max} = {}) {
  // Los indicadores van sin separador de miles: «1.186» se confundiría con un decimal.
  const escribir = n => n == null ? '' : n.toLocaleString('es-CO', {maximumFractionDigits: 6, useGrouping: tipo === 'razon' ? false : 'always'});
  const i = h('input', {inputmode: 'decimal', autocomplete: 'off', value: escribir(valor)});
  i.leer = () => {
    const n = leerNumero(i.value, tipo, nombre);
    if (max != null && n > max) throw new Error(`«${nombre}» va en decimal: para 70% escribe 0,70 o 70%.`);
    return n;
  };
  // Al salir se reescribe para que se vea cómo se entendió el número.
  i.addEventListener('blur', () => {
    try { i.value = escribir(i.leer()); if (aviso.className === 'error') avisar(''); }
    catch (e) { avisar(e.message, 'error'); }
  });
  return {i, nodo: h('label', {class: 'campo'}, h('span', {}, nombre), i, ayuda && h('small', {}, ayuda))};
}

// ---- procesos ----
const filtros = {texto: '', zona: 'zona', modalidad: '', codigo: '', orden: 'recientes', principal: false, info: false, evaluados: false};
const esInfo = p => /Solicitud de informaci/i.test(p.modalidad || '');
function notaModalidad(p) {
  if (esInfo(p)) return 'Es una consulta al mercado: no adjudica contrato.';
  const menor = /menor cuant/i.test(p.modalidad || '') || /SAMC/i.test(p.referencia);
  if (!menor || /sin manifestacion/i.test(p.modalidad || '')) return '';
  return p.fase === 'Presentación de oferta'
    ? 'Menor cuantía en etapa de ofertas: normalmente solo participa quien ya manifestó interés.'
    : 'Menor cuantía: suele exigir manifestar interés en un plazo corto. Verifica la fecha en SECOP II.';
}
function restante(cierre, ahora) {
  const ms = new Date(cierre) - new Date(ahora);
  if (ms <= 0) return ['Cerrado', true];
  const horas = Math.floor(ms / 36e5);
  return horas < 48 ? [`Faltan ${horas} h`, true] : [`Faltan ${Math.floor(horas / 24)} días`, false];
}
// Números junto a las pestañas.
function contar(d) {
  const n = {newest: d.procesos.filter(p => p.nuevo).length};
  for (const e of ['tentativo', 'presentado']) n[e + 's'] = d.procesos.filter(p => p.seguimiento?.estado === e).length;
  for (const k in n) {
    const a = document.querySelector(`nav a[href="#/${k}"]`);
    a.querySelector('.cuenta')?.remove();
    if (n[k]) a.append(h('span', {class: 'cuenta'}, String(n[k])));
  }
}
function botonBuscar(d, pintar) {
  const boton = h('button', {class: 'principal', disabled: !d.hay_empresa}, 'Buscar en SECOP');
  boton.onclick = () => ocupado(boton, 'Consultando SECOP…', async () => {
    const r = await api('buscar', {}), n = r.procesos.filter(p => p.nuevo).length;
    contar(r);
    if (!boton.isConnected) return;
    pintar(r);
    avisar(`Búsqueda terminada: ${r.ultima.encontrados} procesos con tus códigos. ${n ? n + ' sin revisar en Newest.' : 'No hay nuevos.'}`, 'ok');
  });
  return boton;
}
const consulta = d => h('div', {class: 'suave'}, d.ultima ? `Última consulta: ${fecha(d.ultima.fecha, true)}` : 'Aún no has buscado en SECOP');

// Botones para mover un proceso entre listas. Se redibujan solos; alCambiar recibe los datos al día.
function acciones(p, alCambiar) {
  const caja = h('div', {class: 'fila acciones no-imprimir'});
  const mover = (texto, estado) => {
    const b = h('button', {type: 'button'}, texto);
    b.onclick = () => ocupado(b, 'Guardando…', () => guardar(estado));
    return b;
  };
  async function guardar(estado, fecha) {
    const d = await api('seguimiento', {id: p.id, estado, fecha});
    p.seguimiento = d.procesos.find(x => x.id === p.id)?.seguimiento || null;
    contar(d);
    dibujar();
    if (alCambiar) alCambiar(d);
  }
  function dibujar() {
    const s = p.seguimiento;
    if (!s) return caja.replaceChildren(mover('Agregar a tentativos', 'tentativo'), mover('Marcar como presentado', 'presentado'));
    if (s.estado === 'tentativo') return caja.replaceChildren(h('span', {class: 'etq tentativo'}, 'Tentativo'), mover('Marcar como presentado', 'presentado'), mover('Quitar', null));
    const dia = h('input', {type: 'date', value: s.fecha, 'aria-label': 'Fecha de presentación'});
    dia.onchange = () => dia.value && guardar('presentado', dia.value).then(() => avisar('Fecha guardada.', 'ok'), e => { dia.value = p.seguimiento.fecha; avisar(e.message, 'error'); });
    caja.replaceChildren(h('span', {class: 'etq presentado'}, 'Presentado'), dia, mover('Volver a tentativos', 'tentativo'), mover('Quitar', null));
  }
  dibujar();
  return caja;
}

async function verNewest() {
  pintar(await api('procesos'));
  function pintar(d) {
    contar(d);
    const nuevos = d.procesos.filter(p => p.nuevo);
    const ultimo = d.procesos.filter(p => p.en_ultima).map(p => p.publicado).sort().pop();
    const vistos = (boton, ids) => ocupado(boton, 'Guardando…', async () => pintar(await api('vistos', {ids})));
    const todos = h('button', {}, 'Marcar todos como vistos');
    todos.onclick = () => vistos(todos, nuevos.map(p => p.id));
    mostrar(
      h('div', {class: 'fila entre encabezado'}, h('div', {}, h('h1', {}, 'Newest'), consulta(d)), h('div', {class: 'fila'}, nuevos.length > 0 && todos, botonBuscar(d, pintar))),
      h('p', {class: 'suave'}, 'Procesos que aparecieron por primera vez en tus búsquedas. Siguen aquí hasta que los marques como vistos o los pases a otra lista.'),
      nuevos.map(p => {
        const b = h('button', {type: 'button'}, 'Ya lo vi');
        b.onclick = () => vistos(b, [p.id]);
        return tarjeta(p, d, pintar, b);
      }),
      !nuevos.length && h('div', {class: 'panel vacio'}, 'No hay procesos nuevos sin revisar. Usa «Buscar en SECOP» para consultar si salieron más.',
        ultimo && h('p', {class: 'suave'}, `El más reciente con tus códigos se publicó el ${fecha(ultimo)}.`)));
  }
}
async function verTentativos() {
  const hallados = h('div', {});
  pintar(await api('procesos'));
  function pintar(d) {
    contar(d);
    const lista = d.procesos.filter(p => p.seguimiento?.estado === 'tentativo').sort((a, b) => b.vigente - a.vigente || a.cierre.localeCompare(b.cierre));
    const campo = h('input', {placeholder: 'Ej.: FDLUSA-SAMC-015-2026', 'aria-label': 'Referencia del proceso', autocomplete: 'off'});
    const boton = h('button', {}, 'Buscar referencia');
    const buscar = e => {
      e.preventDefault();
      ocupado(boton, 'Buscando…', async () => {
        const r = await api('referencia', {referencia: campo.value});
        hallados.replaceChildren(...(r.hallados.length
          ? [h('p', {class: 'suave'}, r.hallados.length === 1 ? 'Encontré 1 proceso:' : `Encontré ${r.hallados.length} procesos${r.hallados.length === 20 ? ' (los más recientes)' : ''}. Agrega el que corresponda:`),
            ...r.hallados.map(p => tarjeta(p, r, n => { hallados.replaceChildren(); pintar(n); avisar('Proceso agregado.', 'ok'); }))]
          : [h('p', {}, 'No hay procesos publicados con esa referencia. Escríbela tal como aparece en SECOP II.')]));
      });
    };
    mostrar(
      h('div', {class: 'fila entre encabezado'}, h('div', {}, h('h1', {}, 'Tentativos'), consulta(d)), botonBuscar(d, pintar)),
      h('form', {class: 'panel', onsubmit: buscar}, h('h2', {}, 'Agregar un proceso'),
        h('p', {class: 'suave'}, 'Usa «Agregar a tentativos» en cualquier proceso, o búscalo aquí por su referencia, aunque no sea de tus códigos ni de tu zona.'),
        h('div', {class: 'agregar'}, campo, boton)),
      hallados,
      lista.map(p => tarjeta(p, d, pintar)),
      !lista.length && h('div', {class: 'panel vacio'}, 'Aún no tienes procesos tentativos.'));
  }
}
async function verPresentados() {
  pintar(await api('procesos'));
  function pintar(d) {
    contar(d);
    const lista = d.procesos.filter(p => p.seguimiento?.estado === 'presentado').sort((a, b) => b.seguimiento.fecha.localeCompare(a.seguimiento.fecha));
    mostrar(
      h('div', {class: 'fila entre encabezado'}, h('div', {}, h('h1', {}, 'Presentados'), consulta(d)), botonBuscar(d, pintar)),
      h('p', {class: 'suave'}, '«Buscar en SECOP» también actualiza el estado de estos procesos y muestra a quién se adjudicaron.'),
      lista.map(p => tarjeta(p, d, pintar)),
      !lista.length && h('div', {class: 'panel vacio'}, 'Aún no has marcado procesos como presentados.'));
  }
}
async function verProcesos() {
  pintar(await api('procesos'));

  function pintar(d) {
    contar(d);
    const boton = botonBuscar(d, pintar);
    const lista = h('div', {}), cuenta = h('p', {class: 'suave'});
    const modalidades = [...new Set(d.procesos.map(p => p.modalidad || 'No Definido'))].sort();
    const codigos = [...new Set(d.procesos.flatMap(p => p.coinciden.map(c => c.slice(0, 6) + '00')))].sort();
    const sel = (k, t, ops) => h('label', {class: 'campo'}, h('span', {}, t),
      h('select', {onchange: e => { filtros[k] = e.target.value; listar(); }}, ops.map(([v, x]) => h('option', {value: v, selected: filtros[k] === v}, x))));
    const chk = (k, t) => h('label', {class: 'casilla'}, h('input', {type: 'checkbox', checked: filtros[k], onchange: e => { filtros[k] = e.target.checked; listar(); }}), t);
    function listar() {
      const q = filtros.texto.trim().toLowerCase();
      const vistos = d.procesos.filter(p =>
        (filtros.evaluados ? p.resultado : p.vigente && p.en_ultima) &&
        (filtros.zona === 'zona' ? p.departamento !== 'No Definido' : p.departamento === filtros.zona) &&
        (!filtros.modalidad || (p.modalidad || 'No Definido') === filtros.modalidad) &&
        (!filtros.codigo || p.coinciden.some(c => c.slice(0, 6) === filtros.codigo.slice(0, 6))) &&
        (!filtros.principal || p.por_principal) && (filtros.info || !esInfo(p)) &&
        (!q || [p.referencia, p.entidad, p.nombre, p.objeto].join(' ').toLowerCase().includes(q)));
      if (filtros.orden === 'cierre') vistos.sort((a, b) => a.cierre.localeCompare(b.cierre));
      const sinUb = d.procesos.filter(p => p.vigente && p.en_ultima && p.departamento === 'No Definido').length;
      cuenta.textContent = `${vistos.length} procesos.` + (filtros.zona === 'zona' && sinUb ? ` Hay ${sinUb} más sin ubicación registrada: revísalos en el filtro «Ubicación».` : '');
      const vacio = !d.hay_empresa ? ['Primero confirma los datos de tu empresa. ', h('a', {href: '#/empresa'}, 'Ir a Mi empresa')]
        : d.ultima ? 'Ningún proceso coincide con estos filtros.' : 'Aún no has buscado. Usa «Buscar en SECOP».';
      lista.replaceChildren(...(vistos.length ? vistos.map(p => tarjeta(p, d, n => { d = n; listar(); })) : [h('div', {class: 'panel vacio'}, vacio)]));
    }
    mostrar(
      h('div', {class: 'fila entre encabezado'}, h('div', {}, h('h1', {}, 'Procesos'),
        h('div', {class: 'suave'}, d.ultima ? `Última consulta: ${fecha(d.ultima.fecha, true)}` : 'Bogotá y Cundinamarca, según los códigos de tu RUP')), boton),
      h('div', {class: 'panel'},
        h('div', {class: 'filtros'},
          h('label', {class: 'campo'}, h('span', {}, 'Buscar'), h('input', {type: 'search', placeholder: 'Entidad, referencia u objeto', value: filtros.texto, oninput: e => { filtros.texto = e.target.value; listar(); }})),
          sel('zona', 'Ubicación', [['zona', 'Bogotá y Cundinamarca'], ['Distrito Capital de Bogotá', 'Bogotá'], ['Cundinamarca', 'Cundinamarca'], ['No Definido', 'Sin ubicación registrada']]),
          sel('modalidad', 'Modalidad', [['', 'Todas'], ...modalidades.map(m => [m, m])]),
          sel('codigo', 'Código', [['', 'Todos'], ...codigos.map(c => [c, c])]),
          sel('orden', 'Orden', [['recientes', 'Más recientes'], ['cierre', 'Cierre más próximo']])),
        h('div', {class: 'fila opciones'}, chk('principal', 'Solo si mi código es el principal'), chk('info', 'Incluir solicitudes de información'), chk('evaluados', 'Ver los que ya evalué'))),
      cuenta, lista);
    listar();
  }
}
function tarjeta(p, d, alCambiar, extra) {
  const [falta, urgente] = p.vigente ? restante(p.cierre, d.ahora) : [p.cierre > d.ahora ? 'No disponible' : 'Cerrado', false], nota = notaModalidad(p);
  return h('article', {class: 'panel proceso'},
    h('div', {},
      h('div', {class: 'fila chico suave'}, p.referencia, p.nuevo && h('span', {class: 'etq nuevo'}, 'Nuevo'), p.resultado && h('span', {class: 'etq ' + p.resultado}, RESULTADO[p.resultado])),
      h('h2', {}, 'presupuesto_smmlv' in p ? h('a', {href: '#/proceso/' + encodeURIComponent(p.id)}, p.nombre || 'Sin nombre') : p.nombre || 'Sin nombre'),
      h('p', {}, p.entidad, p.departamento === 'No Definido' && h('span', {class: 'suave'}, ' · Sin ubicación registrada')),
      h('p', {class: 'suave recorte chico'}, p.objeto),
      h('p', {class: 'fila chico'}, h('span', {class: 'etq'}, !p.modalidad || p.modalidad === 'No Definido' ? 'Modalidad sin definir' : p.modalidad), h('span', {class: 'suave'}, p.coinciden.length ? 'Códigos: ' + p.coinciden.join(', ') : 'Ningún código coincide con tu RUP')),
      nota && p.seguimiento?.estado !== 'presentado' && h('p', {class: 'chico suave'}, nota),
      (p.seguimiento || !p.vigente) && h('p', {class: 'chico'}, `Estado en SECOP: ${p.estado || 'sin dato'}`, p.proveedor && `. Adjudicado a ${p.proveedor}`),
      h('div', {class: 'fila acciones'}, acciones(p, alCambiar), extra)),
    h('div', {class: 'derecha'},
      h('div', {class: 'cifra'}, pesos(p.precio_base)),
      p.presupuesto_smmlv && h('div', {class: 'chico suave'}, smm(p.presupuesto_smmlv)),
      h('div', {class: urgente ? 'urgente' : ''}, falta),
      h('div', {class: 'chico suave'}, (p.cierre > d.ahora ? 'Cierra ' : 'Cerró ') + fecha(p.cierre, true)),
      p.afines > 0 && h('div', {class: 'chico suave', title: 'Contratos del RUP con alguno de los códigos que coinciden'}, `Experiencia afín: ${p.afines} contratos, ${smm(p.afines_smmlv)}`)));
}

// ---- evaluación ----
const BUSCADOR = 'https://community.secop.gov.co/Public/Tendering/ContractNoticeManagement/Index?currentLanguage=es-CO&Page=login&Country=CO&SkinName=CCE';
// Los procesos recién publicados traen como enlace la página de inicio de sesión: ahí se ofrece el buscador público.
function enlaceSecop(p) {
  const abrir = {class: 'boton', target: '_blank', rel: 'noopener noreferrer'};
  if (p.url.includes('noticeUID=')) return [h('a', {...abrir, href: p.url}, 'Ver en SECOP II'), h('span', {class: 'chico suave'}, 'SECOP puede pedirte un captcha antes de mostrarlo.')];
  const copiar = () => navigator.clipboard.writeText(p.referencia).then(() => avisar(`Referencia ${p.referencia} copiada. Pégala en el buscador de SECOP II.`, 'ok'), () => {});
  return [h('a', {...abrir, href: BUSCADOR, onclick: copiar}, 'Copiar referencia y buscar en SECOP II'),
    h('span', {class: 'chico suave'}, `Los datos abiertos aún no traen el enlace directo. Busca ${p.referencia}.`)];
}
async function verProceso(id) {
  const ruta = 'evaluacion?id=' + encodeURIComponent(id);
  pintar(await api(ruta));

  function pintar(d) {
    const p = d.proceso, r = d.requisitos, c = {}, nota = notaModalidad(p);
    const num = (k, nombre, o) => (c[k] = campoNumero(nombre, r[k], o)).nodo;
    const opcion = (k, ops) => h('select', {}, ops.map(([v, t]) => h('option', {value: v, selected: (r[k] || ops[0][0]) === v}, t)));
    const modo = opcion('exp_modo', [['alguno', 'Cada contrato tiene al menos uno'], ['todos', 'Cada contrato tiene todos'], ['conjunto', 'Entre todos los contratos se cubren todos']]);
    const nivel = opcion('exp_nivel', [['clase', 'Clase (6 dígitos)'], ['familia', 'Familia (4 dígitos)'], ['segmento', 'Segmento (2 dígitos)']]);
    const codigos = h('textarea', {rows: 2, placeholder: 'Ej.: 80101600, 93141500', value: (r.exp_codigos || []).join(', ')});
    const otros = h('div', {});
    const agregar = (o = {}) => {
      const t = h('input', {value: o.texto || '', 'aria-label': 'Requisito', placeholder: 'Ej.: equipo de trabajo, garantía de seriedad'});
      const s = h('select', {'aria-label': 'Resultado'}, [['verificar', 'Por verificar'], ['cumple', 'Cumple'], ['no_cumple', 'No cumple']].map(([v, x]) => h('option', {value: v, selected: o.estado === v}, x)));
      const f = h('div', {class: 'otro'}, t, s, h('button', {type: 'button', onclick: () => f.remove()}, 'Quitar'));
      f.leer = () => ({texto: t.value, estado: s.value});
      otros.append(f);
    };
    (r.otros || []).forEach(agregar);
    const completo = h('input', {type: 'checkbox', checked: r.completo});
    const boton = h('button', {class: 'principal'}, 'Guardar y evaluar');
    const enviar = e => {
      e.preventDefault();
      ocupado(boton, 'Evaluando…', async () => {
        const datos = {exp_codigos: codigos.value.split(/[,;\s]+/).filter(Boolean), exp_modo: modo.value, exp_nivel: nivel.value,
          otros: [...otros.children].map(f => f.leer()), completo: completo.checked};
        for (const k in c) datos[k] = c[k].i.leer();
        for (const [t, ...ks] of [['capital de trabajo', 'capital_trabajo', 'capital_trabajo_pct'], ['patrimonio', 'patrimonio', 'patrimonio_pct'],
          ['la suma de los contratos', 'exp_smmlv', 'exp_pct', 'exp_pesos'], ['el valor de un solo contrato', 'exp_un_contrato_smmlv', 'exp_un_contrato_pct', 'exp_un_contrato_pesos']])
          if (ks.filter(k => datos[k] != null).length > 1) throw new Error(`En ${t}, llena solo una opción.`);
        pintar(await api(ruta, datos));
        avisar('Requisitos guardados.', 'ok');
        scrollTo(0, 0);
      });
    };
    const form = h('form', {class: 'no-imprimir', onsubmit: enviar},
      h('div', {class: 'panel'}, h('h2', {}, 'Requisitos financieros del pliego'),
        h('p', {class: 'suave'}, 'Deja vacío lo que el pliego no pida.'),
        h('div', {class: 'rejilla'},
          num('liquidez', 'Liquidez, mínimo'),
          num('endeudamiento', 'Endeudamiento, máximo', {max: 1, ayuda: 'Ej.: 0,70 o 70%'}),
          num('cobertura_intereses', 'Cobertura de intereses, mínimo'),
          num('rentabilidad_patrimonio', 'Rentabilidad del patrimonio, mínimo', {max: 1}),
          num('rentabilidad_activo', 'Rentabilidad del activo, mínimo', {max: 1}),
          num('presupuesto', 'Presupuesto oficial ($)', {tipo: 'pesos', ayuda: p.precio_base ? 'Vacío: usa ' + pesos(p.precio_base) : 'SECOP no trae el valor: escríbelo.'}),
          num('capital_trabajo', 'Capital de trabajo, mínimo ($)', {tipo: 'pesos'}),
          num('capital_trabajo_pct', 'o capital como % del presupuesto', {tipo: 'pct', ayuda: 'Ej.: 30'}),
          num('patrimonio', 'Patrimonio, mínimo ($)', {tipo: 'pesos'}),
          num('patrimonio_pct', 'o patrimonio como % del presupuesto', {tipo: 'pct'}))),
      h('div', {class: 'panel'}, h('h2', {}, 'Experiencia'),
        h('h3', {}, 'La suma de los contratos debe ser al menos'),
        h('p', {class: 'chico suave'}, 'Llena solo una opción. Si debe igualar o superar el presupuesto, escribe 100 en el porcentaje.'),
        h('div', {class: 'rejilla'},
          num('exp_pct', '% del presupuesto', {tipo: 'pct', ayuda: 'Ej.: 100'}),
          num('exp_smmlv', 'o en SMMLV', {tipo: 'smmlv'}),
          num('exp_pesos', 'o en pesos ($)', {tipo: 'pesos'})),
        h('h3', {}, 'Un solo contrato debe ser de al menos'),
        h('div', {class: 'rejilla'},
          num('exp_un_contrato_pct', '% del presupuesto', {tipo: 'pct', ayuda: 'Ej.: 50'}),
          num('exp_un_contrato_smmlv', 'o en SMMLV', {tipo: 'smmlv'}),
          num('exp_un_contrato_pesos', 'o en pesos ($)', {tipo: 'pesos'})),
        h('h3', {}, 'Contratos y códigos'),
        h('div', {class: 'rejilla'},
          num('exp_max_contratos', 'Máximo de contratos', {tipo: 'pct'}),
          num('exp_min_contratos', 'Mínimo de contratos', {tipo: 'pct'}),
          h('label', {class: 'campo'}, h('span', {}, 'Cómo se exigen los códigos'), modo),
          h('label', {class: 'campo'}, h('span', {}, 'Nivel del código'), nivel)),
        h('label', {class: 'campo'}, h('span', {}, 'Códigos UNSPSC exigidos'), codigos)),
      h('div', {class: 'panel'}, h('h2', {}, 'Otros requisitos'),
        h('p', {class: 'suave'}, 'Jurídicos, técnicos o de equipo de trabajo. Tú marcas el resultado.'), otros,
        h('button', {type: 'button', onclick: () => agregar()}, 'Agregar requisito')),
      h('div', {class: 'panel'},
        h('label', {class: 'casilla'}, completo, 'Ya ingresé todos los requisitos habilitantes del pliego y sus adendas.'),
        h('p', {class: 'chico suave'}, 'Sin esta confirmación, el resultado favorable será parcial.'), boton));
    const datos = [['Presupuesto', pesos(p.precio_base)], ['Cierre de ofertas', fecha(p.cierre, true)], ['Modalidad', p.modalidad], ['Plazo', p.duracion],
      ['Fase reportada', p.fase || 'Sin dato'], ['Códigos', p.codigos.join(', ')]];
    mostrar(
      h('p', {class: 'no-imprimir'}, h('a', {href: '#/procesos'}, '← Procesos')),
      h('div', {class: 'encabezado'}, h('div', {class: 'suave'}, `${p.referencia} · ${p.entidad}`), h('h1', {}, p.nombre)),
      h('div', {class: 'panel'}, h('p', {}, p.objeto),
        h('div', {class: 'rejilla'}, datos.map(([a, b]) => h('div', {}, h('div', {class: 'chico suave'}, a), b))),
        !p.vigente && h('p', {class: 'urgente'}, 'Ya cerró o no apareció como vigente en la última consulta.'),
        nota && h('p', {class: 'suave'}, nota),
        acciones(p),
        h('div', {class: 'fila no-imprimir'}, enlaceSecop(p),
          h('span', {class: 'chico suave'}, 'El cronograma válido es el de SECOP II: este dato puede tener días de atraso.'))),
      d.empresa ? resultado(d) : h('div', {class: 'panel'}, 'Confirma primero los datos del RUP en ', h('a', {href: '#/empresa'}, 'Mi empresa'), '.'),
      d.empresa && form);
  }
}
function valorFila(x, unidad) {
  if (x == null) return '—';
  if (typeof x === 'string') return x.replace('>=', '≥').replace('<=', '≤').replace(/(\d)\.(\d)/g, '$1,$2');
  if (unidad === 'pesos') return (x < 0 ? '-$' : '$') + nf(Math.abs(x), 0);
  return unidad === 'smmlv' ? smm(x) : nf(x, 4);
}
function resultado(d) {
  const e = d.evaluacion;
  if (!e || e.resultado === 'sin_requisitos') return h('div', {class: 'panel'}, 'Ingresa abajo los requisitos del pliego para saber si tu empresa cumple.');
  const n = x => e.filas.filter(f => f.estado === x).length;
  const texto = {
    cumple: 'La empresa cumple todos los requisitos ingresados.',
    no_cumple: `No cumple ${n('no_cumple')} de ${e.filas.length} puntos.`,
    verificar: `No hay incumplimientos, pero ${n('verificar')} de ${e.filas.length} puntos requieren revisión.`,
    parcial: 'Falta confirmar que ya están todos los requisitos del pliego.'}[e.resultado];
  const hoy = (x, u) => u === 'smmlv' && x != null && h('div', {class: 'chico suave'}, '$' + nf(x * d.smmlv, 0));
  return h('div', {},
    h('div', {class: 'veredicto ' + e.resultado}, h('strong', {}, RESULTADO[e.resultado]), texto),
    h('div', {class: 'panel'},
      h('div', {class: 'fila entre'}, h('h2', {}, 'Detalle'), h('button', {class: 'no-imprimir', onclick: () => print()}, 'Imprimir o guardar PDF')),
      h('div', {class: 'ancha'}, h('table', {},
        h('thead', {}, h('tr', {}, h('th', {}, 'Requisito'), h('th', {class: 'n'}, 'Exigido'), h('th', {class: 'n'}, 'Tu empresa'), h('th', {}, 'Resultado'))),
        h('tbody', {}, e.filas.map(f => h('tr', {},
          h('td', {}, f.nombre, f.detalle && h('div', {class: 'chico suave'}, f.detalle)),
          h('td', {class: 'n'}, valorFila(f.exigido, f.unidad), hoy(f.exigido, f.unidad)), h('td', {class: 'n'}, valorFila(f.tiene, f.unidad), hoy(f.tiene, f.unidad)),
          h('td', {}, h('span', {class: 'etq ' + f.estado}, RESULTADO[f.estado]))))))),
      e.contratos.length > 0 && h('div', {}, h('h2', {}, 'Contratos usados para la experiencia'),
        h('ul', {}, e.contratos.map(c => h('li', {}, `N.º ${c.consecutivo}: ${c.contratante}, ${smm(c.valor)}${c.pesos ? ` ($${nf(c.pesos, 0)}${c.anio ? ' de ' + c.anio : ''})` : ''}`)))),
      h('p', {class: 'chico suave'}, `${d.empresa.nombre}, NIT ${d.empresa.nit}. RUP del ${fecha(d.empresa.fecha_certificado)} con corte a ${fecha(d.empresa.fecha_corte)}. Los SMMLV se muestran en pesos de ${d.smmlv_anio} ($${nf(d.smmlv, 0)} cada uno).`)));
}

// ---- empresa ----
const NOMBRES = {activo_corriente: 'Activo corriente', activo_total: 'Activo total', pasivo_corriente: 'Pasivo corriente', pasivo_total: 'Pasivo total',
  patrimonio: 'Patrimonio', utilidad_operacional: 'Utilidad operacional', gastos_intereses: 'Gastos de intereses', liquidez: 'Liquidez', endeudamiento: 'Endeudamiento',
  cobertura_intereses: 'Cobertura de intereses', rentabilidad_patrimonio: 'Rentabilidad del patrimonio', rentabilidad_activo: 'Rentabilidad del activo'};

function filaContrato(k, tabla) {
  const campo = (titulo, v, tipo) => {
    const i = campoNumero(`${titulo} del contrato ${k.consecutivo}`, v, {tipo}).i;
    i.setAttribute('aria-label', `${titulo}, contrato ${k.consecutivo}`);
    return i;
  };
  const valor = campo('SMMLV', k.valor_smmlv, 'smmlv'), part = campo('Participación en %', k.participacion, 'pct');
  const valorPesos = campo('Valor en pesos', k.valor_pesos, 'pesos'), anio = h('input', {type: 'number', min: 1990, 'aria-label': 'Año de terminación, contrato ' + k.consecutivo, placeholder: 'Año', value: k.anio ?? ''});
  const objeto = h('textarea', {rows: 2, 'aria-label': 'Objeto y notas, contrato ' + k.consecutivo, placeholder: 'Objeto, fechas, población atendida…', value: k.objeto || ''});
  const soportes = h('div', {class: 'chico'}), lectura = h('div', {class: 'chico lectura', role: 'status'}), control = h('div', {class: 'chico suave'});

  // Pesos ÷ SMMLV del año debe dar lo que certifica el RUP.
  function contrastar() {
    let p, r;
    try { p = valorPesos.leer(); r = valor.leer(); } catch { return control.replaceChildren(); }
    const s = tabla[anio.value];
    if (!p || !r || !s) return control.replaceChildren(p ? 'Escribe el año de terminación para contrastarlo con el RUP.' : '');
    const eq = p / s, pc = Number(k.participacion) || 100;
    const ok = [r, r * 100 / pc].some(m => Math.abs(eq - m) <= 0.0101);
    control.className = 'chico ' + (ok ? 'bien' : 'alerta');
    control.replaceChildren(ok ? `Coincide con el RUP (SMMLV de ${anio.value})` : `Da ${smm(eq)} de ${anio.value}; el RUP dice ${smm(r)}`);
  }
  for (const i of [valorPesos, anio, valor]) i.addEventListener('input', contrastar);
  contrastar();
  const usar = c => { valorPesos.value = nf(c.pesos, 2); if (c.anio) anio.value = c.anio; contrastar(); };

  const enlace = (n, base = 'soporte') => `/api/${base}?contrato=${k.id}&nombre=${encodeURIComponent(n)}`;
  async function leer(n) {
    lectura.replaceChildren('Leyendo el valor…');
    let l;
    try { l = await api(enlace(n, 'lectura').slice(5)); }
    catch (e) { return lectura.replaceChildren(e.message); }
    if (!l.candidatos.length) return lectura.replaceChildren('No encontré valores en pesos en el soporte. Escríbelo a mano.');
    const seguros = l.candidatos.filter(c => c.anio);
    const vacio = !valorPesos.value.trim();
    if (seguros.length === 1 && vacio) usar(seguros[0]);
    lectura.replaceChildren(
      h('div', {}, seguros.length === 1 && vacio ? 'Valor encontrado y contrastado con el RUP. Guarda los cambios.'
        : seguros.length ? 'Valores que coinciden con el RUP primero. Elige uno:' : 'Ningún valor coincide con los SMMLV del RUP. Compara con el documento y elige:'),
      l.ocr && h('div', {class: 'suave'}, 'Leído de un escaneo: revisa las cifras.'),
      ...l.candidatos.map(c => h('div', {class: 'candidato'},
        h('button', {type: 'button', class: 'enlace', onclick: () => usar(c)}, '$' + nf(c.pesos, 2)), c.anio && h('span', {class: 'bien'}, ` coincide, ${c.anio}`), h('div', {class: 'suave'}, '…' + c.contexto + '…'))));
  }
  const listar = l => soportes.replaceChildren(...l.map(n => h('div', {}, h('a', {href: enlace(n), target: '_blank'}, n), ' · ', h('button', {type: 'button', class: 'enlace', onclick: () => leer(n)}, 'Leer valor'))));
  listar(k.soportes);
  const archivo = h('input', {type: 'file', accept: '.pdf,.png,.jpg,.jpeg', hidden: true});
  const boton = h('button', {class: 'enlace chico', type: 'button', onclick: () => archivo.click()}, 'Adjuntar soporte');
  archivo.onchange = () => archivo.files[0] && ocupado(boton, 'Subiendo…', async () => {
    const f = archivo.files[0];
    try {
      const l = (await api(enlace(f.name).slice(5), f)).soportes, nuevo = l.find(n => !k.soportes.includes(n));
      k.soportes = l;
      listar(l);
      if (nuevo) await leer(nuevo);
    } finally { archivo.value = ''; }
  });
  const tr = h('tr', {}, h('td', {class: 'n'}, String(k.consecutivo)),
    h('td', {}, k.contratante || '—', k.consorcio && h('div', {class: 'chico suave'}, k.contratista), h('div', {class: 'chico suave'}, k.codigos.join(', '))),
    h('td', {class: 'angosta'}, valor), h('td', {class: 'angosta'}, part),
    h('td', {class: 'pesos'}, valorPesos, anio, control), h('td', {class: 'soportes'}, objeto, soportes, boton, archivo, lectura));
  tr.leer = () => ({id: k.id, valor_smmlv: valor.leer(), participacion: part.leer(), objeto: objeto.value, valor_pesos: valorPesos.leer(), anio: anio.value ? Number(anio.value) : null});
  return tr;
}
async function verEmpresa() {
  pintar(await api('empresa'));

  function pintar(d) {
    const e = d.borrador || d.empresa;
    const archivo = h('input', {type: 'file', accept: 'application/pdf', hidden: true});
    const boton = h('button', {class: e ? '' : 'principal', onclick: () => archivo.click()}, e ? 'Cargar otro RUP' : 'Cargar RUP en PDF');
    archivo.onchange = () => archivo.files[0] && ocupado(boton, 'Leyendo el RUP…', async () => {
      pintar(await api('rup', archivo.files[0]));
      avisar('RUP leído. Revisa los datos y confírmalos.', 'ok');
    });
    const cab = h('div', {class: 'fila entre encabezado'}, h('div', {}, h('h1', {}, 'Mi empresa'),
      h('div', {class: 'suave'}, 'Los datos salen de tu RUP y se guardan solo en este equipo.')), h('div', {}, boton, archivo));
    if (!e) return mostrar(cab, h('div', {class: 'panel vacio'}, 'Carga el certificado RUP original en PDF, no un escaneo.'));
    const c = {financiero: {}, indicadores: {}};
    const grupo = (g, tipo) => Object.keys(e[g]).map(k => (c[g][k] = campoNumero(NOMBRES[k], e[g][k],
      {tipo, ayuda: g === 'indicadores' && e.calculados[k] != null ? 'Calculado: ' + nf(e.calculados[k], 4) : null})).nodo);
    const limite = campoNumero('Límite del representante legal (SMMLV)', e.limite_representante_smmlv, {tipo: 'smmlv', ayuda: 'Por encima necesita autorización.'});
    const filas = e.contratos.map(k => filaContrato(k, d.smmlv)), conPesos = e.contratos.filter(k => k.valor_pesos);
    const guardar = h('button', {class: 'principal'}, d.borrador ? 'Confirmar y guardar' : 'Guardar cambios');
    guardar.onclick = () => ocupado(guardar, 'Guardando…', async () => {
      const datos = {borrador: !!d.borrador, financiero: {}, indicadores: {}, limite_representante_smmlv: limite.i.leer(), contratos: filas.map(f => f.leer())};
      for (const g of ['financiero', 'indicadores']) for (const k in c[g]) datos[g][k] = c[g][k].i.leer();
      pintar(await api('empresa', datos));
      avisar('Datos de la empresa guardados.', 'ok');
      scrollTo(0, 0);
    });
    const total = e.contratos.reduce((s, k) => s + (k.valor_propio || 0), 0);
    mostrar(cab,
      d.borrador && h('div', {class: 'veredicto verificar'}, h('strong', {}, 'Revisa y confirma'), 'Compara estos datos con el PDF. No se usarán en las evaluaciones hasta que los confirmes al final de la página.'),
      e.avisos.length > 0 && h('div', {class: 'panel'}, h('h2', {}, 'Advertencias de la lectura'), h('ul', {}, e.avisos.map(a => h('li', {}, a)))),
      h('div', {class: 'panel'}, h('h2', {}, e.nombre),
        h('p', {class: 'suave'}, `NIT ${e.nit} · RUP expedido el ${fecha(e.fecha_certificado)} · Corte financiero ${fecha(e.fecha_corte)} · ${e.en_firme ? 'En firme' : 'No consta que esté en firme'}`),
        h('p', {}, `Capital de trabajo: ${valorFila(e.calculados.capital_trabajo, 'pesos')} · Experiencia: ${e.contratos.length} contratos, ${smm(total)}`),
        h('div', {class: 'rejilla'}, limite.nodo)),
      h('div', {class: 'panel'}, h('h2', {}, 'Indicadores certificados'), h('div', {class: 'rejilla'}, grupo('indicadores', 'razon'))),
      h('div', {class: 'panel'}, h('h2', {}, 'Información financiera ($)'), h('div', {class: 'rejilla'}, grupo('financiero', 'pesos'))),
      h('div', {class: 'panel'}, h('h2', {}, `Códigos UNSPSC (${e.codigos.length})`), h('p', {}, e.codigos.join(', '))),
      h('div', {class: 'panel'}, h('h2', {}, 'Experiencia'), h('p', {class: 'suave'}, 'En consorcios y uniones temporales se cuenta el valor por tu participación. Escribe el valor original en pesos y el año de terminación, o adjunta el soporte para leerlos.'),
        conPesos.length > 0 && h('p', {}, `Valor original registrado: $${nf(conPesos.reduce((s, k) => s + k.valor_pesos, 0), 0)} en ${conPesos.length} de ${e.contratos.length} contratos.`),
        h('div', {class: 'ancha'}, h('table', {},
          h('thead', {}, h('tr', {}, h('th', {class: 'n'}, 'N.º'), h('th', {}, 'Contratante y códigos'), h('th', {}, 'SMMLV'), h('th', {}, 'Particip. %'), h('th', {}, 'Valor en pesos y año'), h('th', {}, 'Objeto y soportes'))),
          h('tbody', {}, filas)))),
      guardar);
  }
}

// ---- ajustes ----
async function verAjustes() {
  const a = await api('ajustes');
  const v = campoNumero('SMMLV ($)', a.smmlv, {tipo: 'pesos'}), y = h('input', {type: 'number', value: a.smmlv_anio});
  const b = h('button', {class: 'principal'}, 'Guardar');
  b.onclick = () => ocupado(b, 'Guardando…', async () => {
    await api('ajustes', {smmlv: v.i.leer(), smmlv_anio: Number(y.value)});
    await verAjustes();
    avisar('Ajustes guardados.', 'ok');
  });
  mostrar(h('div', {class: 'encabezado'}, h('h1', {}, 'Ajustes')),
    h('div', {class: 'panel'}, h('h2', {}, 'Salario mínimo'), h('p', {class: 'suave'}, 'Convierte presupuestos a SMMLV. Actualízalo cada enero.'),
      a.smmlv_anio !== new Date().getFullYear() && h('p', {class: 'urgente'}, `El valor guardado es de ${a.smmlv_anio}. Actualízalo.`),
      h('div', {class: 'rejilla'}, v.nodo, h('label', {class: 'campo'}, h('span', {}, 'Año'), y)), b),
    h('div', {class: 'panel'}, h('h2', {}, 'Zona de búsqueda'), h('p', {}, 'Bogotá y Cundinamarca, según la ubicación registrada de la entidad. No se filtra por presupuesto.')));
}

async function ir() {
  avisar('');
  const [, ruta = 'procesos', id] = location.hash.split('/');
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('activa', a.hash === '#/' + (ruta === 'proceso' ? 'procesos' : ruta)));
  const vistas = {newest: verNewest, tentativos: verTentativos, presentados: verPresentados, empresa: verEmpresa, ajustes: verAjustes, proceso: () => verProceso(decodeURIComponent(id))};
  try { await (vistas[ruta] || verProcesos)(); scrollTo(0, 0); }
  catch (e) { vista.replaceChildren(); avisar(e.message, 'error'); }
}
addEventListener('hashchange', ir);
ir();
api('procesos').then(contar, () => {});
