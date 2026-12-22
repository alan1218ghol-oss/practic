"use strict";

const $ = (id) => document.getElementById(id);
const assets = new URL(".", document.currentScript.src);
const MiB = 1024 ** 2;
const labels = { pdf: "PDF", jpeg: "JPEG", png: "PNG", webp: "WebP", zip: "ZIP" };
const modes = {
  convert: {
    title: "Перетащите файл сюда",
    info: "DOCX, PNG, JPEG или WebP до 20 МБ",
    examples: [
      ["route.docx", "route.docx"],
      ["lake.png", "lake.png"],
    ],
    submit: "Конвертировать",
  },
  batch: {
    title: "Перетащите файлы сюда",
    info: "До 10 документов или изображений в один ZIP",
    examples: [["Два изображения", "lake.png", "lake.jpg"]],
    submit: "Создать ZIP",
  },
  merge: {
    title: "Перетащите PDF сюда",
    info: "От 2 до 10 файлов, до 300 страниц в сумме",
    examples: [["Два PDF", "results/route.pdf", "checklist.pdf"]],
    submit: "Объединить PDF",
  },
};

const tabs = document.querySelectorAll("[data-mode]");
let mode,
  files,
  target,
  busy = false;
let objectURL = null;
let activeResult = null;
let entries = loadHistory();

function extension(name) {
  const ext = name.toLowerCase().match(/\.([a-z]+)$/)?.[1];
  return ext === "jpg" ? "jpeg" : ext;
}

function size(n) {
  return n < MiB
    ? Math.ceil(n / 1024) + " КБ"
    : (n / MiB).toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + " МБ";
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + name);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function fileIcon(name) {
  const img = new Image();
  const type = extension(name);
  img.alt = "";
  img.src = new URL((["pdf", "docx", "zip"].includes(type) ? type : "image") + ".svg", assets);
  return img;
}

function description(name, info) {
  const div = document.createElement("div");
  div.className = "details";
  const sub = document.createElement("small");
  sub.textContent = info;
  div.append(name, sub);
  return div;
}

function message(text = "") {
  $("feedback").hidden = !text;
  $("feedback").textContent = text;
}

function lock(value) {
  busy = value;
  document
    .querySelectorAll("main button,main input,.tabs button")
    .forEach((el) => (el.disabled = value));
  $("go").querySelector("span").textContent = value ? "Обработка…" : modes[mode].submit;
}

function show(view) {
  for (const name of ["drop", "selected", "done"]) $(name).hidden = name !== view;
  $("examples").hidden = view !== "drop";
  $("actions").hidden = view === "drop";
  if (objectURL) URL.revokeObjectURL(objectURL);
  objectURL = null;
  message();
}

function reset(nextMode) {
  document.querySelector(".thumbnail")?.remove();
  mode = nextMode;
  files = [];
  target = null;
  activeResult = null;
  $("filelist").replaceChildren();
  $("resultArt").replaceChildren();
  $("download").removeAttribute("href");
  tabs.forEach((tab) => tab.setAttribute("aria-pressed", String(tab.dataset.mode === mode)));
  $("picker").multiple = mode !== "convert";
  $("picker").accept = mode === "merge" ? ".pdf" : ".docx,.png,.jpeg,.jpg,.webp";
  $("dropTitle").textContent = modes[mode].title;
  $("details").textContent = modes[mode].info;
  $("choose").querySelector("span").textContent = mode === "convert" ? "Выбрать файл" : "Выбрать файлы";
  $("sampleFiles").replaceChildren();
  for (const [label, ...paths] of modes[mode].examples) {
    const button = document.createElement("button");
    button.className = "sample";
    button.append(fileIcon(paths[0]), label);
    button.onclick = () => openExample(paths);
    $("sampleFiles").append(button);
  }
  show("drop");
}

async function openExample(paths) {
  lock(true);
  try {
    const items = await Promise.all(
      paths.map(async (path) => {
        const r = await fetch("/examples/" + path);
        if (!r.ok) throw new Error();
        return new File([await r.blob()], path.split("/").pop());
      }),
    );
    addFiles(items);
  } catch {
    message("Не удалось загрузить пример. Попробуйте ещё раз.");
  } finally {
    lock(false);
  }
}

function outputs(items) {
  if (mode === "merge") return ["pdf"];
  const inputs = items.map((file) => extension(file.name));
  if (inputs.every((ext) => ext === "docx")) return ["pdf"];
  if (inputs.includes("docx")) return [];
  return ["jpeg", "png", "webp"].filter((ext) => !inputs.includes(ext));
}

function addFiles(items) {
  if (!items.length) return;
  const pending = mode === "convert" ? [...items] : files.concat([...items]);
  if (mode === "convert" && pending.length > 1)
    return message("Для нескольких файлов выберите вкладку «Пакетом».");
  if (pending.length > 10) return message("Можно добавить до 10 файлов.");
  for (const file of pending) {
    const type = extension(file.name);
    if (!file.size) return message("Файл пуст. Выберите другой.");
    if (file.size > 20 * MiB) return message("Один файл не должен превышать 20 МБ.");
    if (mode === "merge" && type !== "pdf") return message("Для объединения подходят только PDF.");
    if (mode !== "merge" && !["docx", "png", "jpeg", "webp"].includes(type)) {
      return message("Формат не поддерживается. Выберите DOCX, PNG, JPEG или WebP.");
    }
  }
  if (pending.reduce((sum, file) => sum + file.size, 0) >= 50 * MiB) {
    return message("Размер запроса превышает 50 МБ. Разделите файлы на несколько групп.");
  }
  if (!outputs(pending).length)
    return message("Нет общего выходного формата. Разделите файлы на несколько групп.");
  files = pending;
  renderFiles();
}

function rowAction(name, label, action) {
  const btn = document.createElement("button");
  btn.className = "icon-button";
  btn.append(icon(name));
  btn.title = label;
  btn.setAttribute("aria-label", label);
  btn.onclick = action;
  return btn;
}

function move(from, to) {
  [files[to], files[from]] = [files[from], files[to]];
  renderFiles();
  $("filelist").children[to].querySelector("button")?.focus();
}

function showThumbnail(file) {
  const box = document.createElement("div");
  box.className = "thumbnail";
  const img = new Image();
  img.alt = "Предпросмотр изображения";
  objectURL = URL.createObjectURL(file);
  img.src = objectURL;
  img.onerror = () => box.remove();
  box.append(img);
  $("filelist").after(box);
}

function updateHint() {
  const hints = {
    jpeg: "Прозрачные области станут белыми.",
    png: "PNG сохранит прозрачность, если она есть в исходнике.",
    webp: "WebP поддерживает прозрачность и сжимает изображение.",
    pdf: "Текст, таблицы и иллюстрации будут перенесены в PDF.",
  };
  $("hint").textContent =
    mode === "merge"
      ? "Страницы попадут в PDF в порядке файлов в списке. Меняйте его стрелками."
      : (mode === "batch" ? "Все результаты попадут в один ZIP. " : "") + hints[target];
}

function renderFiles() {
  document.querySelector(".thumbnail")?.remove();
  if (!files.length) return reset(mode);
  show("selected");
  $("caption").textContent = mode === "convert" ? "Исходный файл" : "Файлы (" + files.length + ")";
  $("add").textContent = mode === "convert" ? "Заменить" : "+ Добавить";
  $("filelist").replaceChildren();
  files.forEach((file, i) => {
    const row = document.createElement("li");
    if (mode !== "convert") {
      const index = document.createElement("span");
      index.className = "number";
      index.textContent = String(i + 1).padStart(2, "0");
      row.append(index);
    }
    row.append(fileIcon(file.name), description(file.name, size(file.size)));
    const buttons = document.createElement("div");
    buttons.className = "row-buttons";
    if (mode === "merge") {
      if (i > 0) buttons.append(rowAction("up", "Переместить выше", () => move(i, i - 1)));
      if (i < files.length - 1)
        buttons.append(rowAction("down", "Переместить ниже", () => move(i, i + 1)));
    }
    buttons.append(
      rowAction("close", "Убрать файл", () => {
        files.splice(i, 1);
        renderFiles();
      }),
    );
    row.append(buttons);
    $("filelist").append(row);
  });
  const allowed = outputs(files);
  if (!allowed.includes(target)) target = allowed[0];
  if (mode === "convert" && target !== "pdf") showThumbnail(files[0]);
  $("formats").replaceChildren();
  $("choices").hidden = mode === "merge";
  $("mergeTitle").hidden = mode !== "merge";
  for (const format of allowed) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "radio";
    input.name = "format";
    input.value = format;
    input.checked = target === format;
    input.onchange = () => {
      target = format;
      updateHint();
    };
    label.append(input, labels[format]);
    $("formats").append(label);
  }
  $("go").querySelector("span").textContent = modes[mode].submit;
  $("reset").textContent = "Сбросить";
  $("status").textContent = "Всего " + size(files.reduce((sum, f) => sum + f.size, 0));
  updateHint();
}

function displayResult(data) {
  show("done");
  files = [];
  $("filelist").replaceChildren();
  document.querySelector(".thumbnail")?.remove();
  activeResult = data;
  const art = fileIcon(data.filename);
  if (["png", "jpeg", "webp"].includes(data.format)) {
    art.src = data.download_url;
    art.alt = "Результат преобразования";
    art.className = "preview";
    art.onerror = () => $("resultArt").replaceChildren(fileIcon(data.filename));
  }
  $("resultArt").replaceChildren(art);
  $("summary").textContent = data.filename + " · " + size(data.size_bytes);
  $("download").href = data.download_url;
  $("download").download = data.filename;
  $("download").querySelector("span").textContent = "Скачать " + labels[data.format];
  $("reset").textContent = "Обработать ещё";
  $("status").textContent = expiration(data);
  $("outTitle").focus({ preventScroll: true });
}

async function processFiles() {
  if (busy) return;
  if (mode === "merge" && files.length < 2) return message("Добавьте ещё один PDF.");
  message();
  const form = new FormData();
  for (const file of files) form.append(mode === "convert" ? "file" : "files", file);
  if (mode !== "merge") form.append("format", target);
  lock(true);
  try {
    const r = await fetch("/api/" + mode, { method: "POST", body: form });
    const data = await r.json();
    if (!r.ok) return message(data.message || "Ошибка обработки файла.");
    entries.unshift(data);
    displayResult(data);
    refreshHistory();
  } catch {
    message("Нет ответа от сервиса. Проверьте соединение и повторите запрос.");
  } finally {
    lock(false);
  }
}

// Записи живут только в текущей вкладке. Сами файлы остаются на сервере.
function loadHistory() {
  try {
    const history = JSON.parse(sessionStorage.getItem("smena.results"));
    return history.filter(
      (item) =>
        typeof item.filename === "string" && /^\/api\/files\/[a-f0-9]{32}$/.test(item.download_url),
    );
  } catch {
    return [];
  }
}

function expiration(item) {
  return (
    "Доступен до " +
    new Date(item.expires_at).toLocaleTimeString("ru-RU", {
      hour: "2-digit",
      minute: "2-digit",
    })
  );
}

function refreshHistory() {
  const now = Date.now();
  entries = entries.filter((item) => Date.parse(item.expires_at) > now).slice(0, 50);
  try {
    sessionStorage.setItem("smena.results", JSON.stringify(entries));
  } catch {
    // В приватном режиме список может быть доступен только до перезагрузки.
  }
  $("count").hidden = !entries.length;
  $("count").textContent = entries.length;
  if (activeResult && Date.parse(activeResult.expires_at) <= now) {
    reset(mode);
    message("Срок хранения результата истёк. Загрузите исходный файл повторно.");
  }
  if ($("recent").open) renderHistory();
}

function renderHistory() {
  $("recentList").replaceChildren();
  $("recentIntro").textContent = entries.length
    ? "Здесь видны последние результаты в этой вкладке. Когда срок хранения истечёт, ссылка исчезнет."
    : "Здесь появятся ссылки на готовые файлы, которые вы обработаете в этой вкладке.";
  $("clear").hidden = !entries.length;
  for (const item of entries) {
    const row = document.createElement("li");
    const link = document.createElement("a");
    link.className = "icon-button";
    link.href = item.download_url;
    link.download = item.filename;
    link.setAttribute("aria-label", "Скачать " + item.filename);
    link.append(icon("downloadIcon"));
    row.append(
      fileIcon(item.filename),
      description(item.filename, size(item.size_bytes) + " · " + expiration(item)),
      link,
    );
    $("recentList").append(row);
  }
}

function openGuide(limitsOnly) {
  $("instructions").hidden = limitsOnly;
  $("limitTitle").hidden = limitsOnly;
  $("guideTitle").textContent = limitsOnly ? "Форматы и ограничения" : "Справка";
  $("guide").showModal();
  $("guide").scrollTop = 0;
}

$("picker").onchange = (event) => {
  addFiles(event.target.files);
  event.target.value = "";
};
$("drop").onclick = $("add").onclick = () => {
  if (!busy) $("picker").click();
};
$("reset").onclick = () => {
  reset(mode);
  $("choose").focus();
};
$("go").onclick = processFiles;
tabs.forEach(
  (tab) =>
    (tab.onclick = () => {
      if (tab.dataset.mode !== mode) reset(tab.dataset.mode);
    }),
);
$("history").onclick = () => {
  refreshHistory();
  renderHistory();
  $("recent").showModal();
};
$("clear").onclick = () => {
  entries = [];
  refreshHistory();
};
$("limits").onclick = () => openGuide(true);
$("help").onclick = () => openGuide(false);
document.querySelectorAll("[data-close]").forEach((btn) => {
  btn.onclick = () => btn.closest("dialog").close();
});
document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.onclick = (event) => {
    const box = dialog.getBoundingClientRect();
    if (
      event.clientX < box.left ||
      event.clientX > box.right ||
      event.clientY < box.top ||
      event.clientY > box.bottom
    )
      dialog.close();
  };
});

const panel = document.querySelector(".window");
function canAdd() {
  return !busy && $("done").hidden && !document.querySelector("dialog[open]");
}
document.ondragover = (event) => {
  event.preventDefault();
  if (canAdd() && event.dataTransfer.types.includes("Files")) panel.classList.add("drag");
};
document.ondragleave = (event) => {
  if (!event.relatedTarget) panel.classList.remove("drag");
};
document.ondrop = (event) => {
  event.preventDefault();
  panel.classList.remove("drag");
  if (canAdd()) addFiles(event.dataTransfer.files);
};
document.onpaste = (event) => {
  if (canAdd() && event.clipboardData.files.length) addFiles(event.clipboardData.files);
};

async function checkHealth() {
  try {
    const r = await fetch("/api/health");
    const data = await r.json();
    if (!r.ok || data.status !== "ok") throw new Error();
    const seconds = data.ttl_seconds;
    const delay =
      seconds === 3600 ? "1 час" : seconds % 60 === 0 ? seconds / 60 + " мин." : seconds + " сек.";
    $("ttl").textContent = "Результаты удаляются через " + delay;
    if (!data.docx_available)
      message("LibreOffice недоступен. Пока можно работать с изображениями и объединять PDF.");
  } catch {
    message("Не удалось подключиться к серверу. Попробуйте обновить страницу.");
  }
}

reset("convert");
checkHealth();
refreshHistory();
setInterval(() => {
  const expired = (item) => Date.parse(item.expires_at) <= Date.now();
  if (entries.some(expired) || (activeResult && expired(activeResult))) refreshHistory();
}, 5000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refreshHistory();
});
