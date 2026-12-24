(function () {
  "use strict";

  const StudyUI = {};

  const STATUS_LABELS = {
    queued: "排队中",
    processing: "AI 识别中",
    pending_review: "待审核",
    approved: "已发布",
    ai_failed: "AI 识别失败",
    reviewing: "老师审核中",
  };

  async function api(path, options) {
    const opts = options || {};
    const method = opts.method || "GET";
    const headers = { Accept: "application/json" };
    const init = {
      method,
      credentials: "same-origin",
      headers,
    };
    if (opts.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (error) {
      throw new Error("网络连接失败，请检查网络后重试");
    }
    const text = await response.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        data = null;
      }
    }
    if (!response.ok) {
      if (response.status === 401 && opts.redirectOn401 !== false) {
        window.location.href = "/login";
      }
      const message =
        (data && data.error) || "请求失败，请稍后重试（" + response.status + "）";
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }
    return data;
  }

  function showToast(message, type) {
    let region = document.getElementById("toast-region");
    if (!region) {
      region = document.createElement("div");
      region.id = "toast-region";
      region.className = "toast-region";
      region.setAttribute("aria-live", "polite");
      document.body.appendChild(region);
    }
    const toast = document.createElement("div");
    toast.className = "toast" + (type ? " " + type : "");
    toast.textContent = message;
    region.appendChild(toast);
    window.setTimeout(function () {
      toast.remove();
    }, 3800);
  }

  function setButtonBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      if (button.dataset.busy === "1") return;
      button.dataset.idleText = button.textContent;
      button.dataset.busy = "1";
      button.disabled = true;
      button.textContent = busyText || "处理中…";
    } else {
      button.dataset.busy = "";
      button.disabled = false;
      if (button.dataset.idleText) {
        button.textContent = button.dataset.idleText;
      }
    }
  }

  function formatDate(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleString("zh-CN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function statusLabel(status) {
    return STATUS_LABELS[status] || status || "";
  }

  function makeStatusBadge(status) {
    const badge = document.createElement("span");
    badge.className = "status-badge status-" + status;
    badge.textContent = statusLabel(status);
    return badge;
  }

  function createElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function renderMath(element, text) {
    if (!element) return;
    element.textContent = text || "";
    if (typeof window.renderMathInElement !== "function") return;
    try {
      window.renderMathInElement(element, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\[", right: "\\]", display: true },
          { left: "\\(", right: "\\)", display: false },
          { left: "$", right: "$", display: false },
        ],
        throwOnError: false,
        strict: "ignore",
      });
    } catch (error) {
      // Keep the readable plain text if a formula cannot be rendered.
    }
  }

  function openDialog(dialog) {
    if (!dialog) return;
    if (dialog.open) return;
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function closeDialog(dialog) {
    if (!dialog) return;
    if (typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.removeAttribute("open");
    }
  }

  function setHeaderUser(user) {
    if (!user) return;
    const name = document.getElementById("header-user-name");
    const avatar = document.getElementById("header-user-avatar");
    if (name) name.textContent = user.display_name || user.username;
    if (avatar) {
      avatar.textContent = (user.display_name || user.username || "?").slice(0, 1);
    }
  }

  async function logout() {
    try {
      await api("/api/auth/logout", { method: "POST", redirectOn401: false });
    } catch (error) {
      // Even if the server is unavailable, clear the local page state.
    }
    window.location.href = "/login";
  }

  async function requireRole(role) {
    const data = await api("/api/me");
    const user = data.user;
    if (role === "student" && user.role !== "student") {
      window.location.replace("/teacher");
      return null;
    }
    if (role === "teacher" && user.role !== "teacher") {
      window.location.replace("/student");
      return null;
    }
    setHeaderUser(user);
    return user;
  }

  function initDialogs() {
    document.querySelectorAll("[data-close-dialog]").forEach(function (button) {
      if (button.dataset.bound === "1") return;
      button.dataset.bound = "1";
      button.addEventListener("click", function () {
        const dialog = button.closest("dialog");
        closeDialog(dialog);
      });
    });
    document.querySelectorAll("dialog").forEach(function (dialog) {
      if (dialog.dataset.backdropBound === "1") return;
      dialog.dataset.backdropBound = "1";
      dialog.addEventListener("click", function (event) {
        if (event.target === dialog) closeDialog(dialog);
      });
    });
    const logoutButton = document.getElementById("logout-btn");
    if (logoutButton && logoutButton.dataset.bound !== "1") {
      logoutButton.dataset.bound = "1";
      logoutButton.addEventListener("click", logout);
    }
  }

  function initPasswordDialog() {
    const dialog = document.getElementById("password-dialog");
    if (!dialog || dialog.dataset.bound === "1") return;
    dialog.dataset.bound = "1";
    const openButton = document.getElementById("account-btn");
    const form = document.getElementById("password-form");
    const errorBox = document.getElementById("password-error");
    const submit = document.getElementById("password-submit");
    if (!form) return;
    if (openButton) {
      openButton.addEventListener("click", function () {
        form.reset();
        if (errorBox) {
          errorBox.hidden = true;
          errorBox.textContent = "";
        }
        openDialog(dialog);
      });
    }
    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }
      const current = form.elements.current_password.value;
      const next = form.elements.new_password.value;
      const confirm = form.elements.confirm_password.value;
      if (!current || !next) {
        showFormError(errorBox, "请填写当前密码和新密码");
        return;
      }
      if (next !== confirm) {
        showFormError(errorBox, "两次输入的新密码不一致");
        return;
      }
      if (next.length < 8) {
        showFormError(errorBox, "新密码至少需要 8 位");
        return;
      }
      setButtonBusy(submit, true, "保存中…");
      try {
        await api("/api/account/password", {
          method: "POST",
          body: { current_password: current, new_password: next },
        });
        closeDialog(dialog);
        showToast("密码已更新", "success");
      } catch (error) {
        showFormError(errorBox, error.message);
      } finally {
        setButtonBusy(submit, false);
      }
    });
  }

  function showFormError(errorBox, message) {
    if (!errorBox) {
      showToast(message, "error");
      return;
    }
    errorBox.textContent = message;
    errorBox.hidden = false;
  }

  async function fileToJpegDataURL(file) {
    if (!file) throw new Error("请选择一张题目图片");
    if (!file.type || !file.type.startsWith("image/")) {
      throw new Error("请选择 JPG、PNG 或 WebP 图片");
    }
    if (file.size > 30 * 1024 * 1024) {
      throw new Error("图片太大了，请选择小于 30MB 的图片");
    }
    let source = null;
    let objectUrl = null;
    try {
      if (typeof window.createImageBitmap === "function") {
        try {
          source = await window.createImageBitmap(file, {
            imageOrientation: "from-image",
          });
        } catch (error) {
          source = null;
        }
      }
      if (!source) {
        objectUrl = URL.createObjectURL(file);
        source = await new Promise(function (resolve, reject) {
          const image = new Image();
          image.onload = function () {
            resolve(image);
          };
          image.onerror = function () {
            reject(new Error("无法读取这张图片，请换一张 JPG/PNG 图片或截图后上传"));
          };
          image.src = objectUrl;
        });
      }
      const originalWidth = source.width || source.naturalWidth;
      const originalHeight = source.height || source.naturalHeight;
      if (!originalWidth || !originalHeight) {
        throw new Error("图片尺寸异常，请换一张图片");
      }
      const maxDimension = 1600;
      const scale = Math.min(
        1,
        maxDimension / Math.max(originalWidth, originalHeight)
      );
      const width = Math.max(1, Math.round(originalWidth * scale));
      const height = Math.max(1, Math.round(originalHeight * scale));
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("当前浏览器无法压缩这张图片，请更换浏览器重试");
      context.fillStyle = "#ffffff";
      context.fillRect(0, 0, width, height);
      context.drawImage(source, 0, 0, width, height);
      return canvas.toDataURL("image/jpeg", 0.86);
    } finally {
      if (source && typeof source.close === "function") {
        try {
          source.close();
        } catch (error) {
          // Ignore.
        }
      }
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    }
  }

  function toggleDialog(dialog, visible) {
    if (visible) openDialog(dialog);
    else closeDialog(dialog);
  }

  function encodeHeaderText(value) {
    const text = value || "";
    const bytes = new TextEncoder().encode(text);
    let binary = "";
    for (let index = 0; index < bytes.length; index += 0x8000) {
      binary += String.fromCharCode.apply(
        null,
        bytes.subarray(index, Math.min(index + 0x8000, bytes.length))
      );
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function initVideoDialog() {
    const dialog = document.getElementById("video-dialog");
    const player = document.getElementById("video-player");
    if (!dialog || !player || dialog.dataset.videoBound === "1") return;
    dialog.dataset.videoBound = "1";
    dialog.addEventListener("close", function () {
      player.pause();
      player.removeAttribute("src");
      player.load();
    });
  }

  function openVideo(video) {
    const dialog = document.getElementById("video-dialog");
    const player = document.getElementById("video-player");
    if (!dialog || !player) return;
    initVideoDialog();
    const title = document.getElementById("video-dialog-title");
    const description = document.getElementById("video-dialog-description");
    if (title) title.textContent = video.title || "讲解视频";
    if (description) description.textContent = video.description || "";
    player.pause();
    player.removeAttribute("src");
    player.src =
      video.url ||
      "/api/videos/" + encodeURIComponent(video.id) + "/content";
    player.load();
    openDialog(dialog);
  }

  document.addEventListener("DOMContentLoaded", function () {
    initDialogs();
    initPasswordDialog();
    initVideoDialog();
  });

  StudyUI.api = api;
  StudyUI.showToast = showToast;
  StudyUI.setButtonBusy = setButtonBusy;
  StudyUI.formatDate = formatDate;
  StudyUI.statusLabel = statusLabel;
  StudyUI.makeStatusBadge = makeStatusBadge;
  StudyUI.createElement = createElement;
  StudyUI.renderMath = renderMath;
  StudyUI.openDialog = openDialog;
  StudyUI.closeDialog = closeDialog;
  StudyUI.setHeaderUser = setHeaderUser;
  StudyUI.logout = logout;
  StudyUI.requireRole = requireRole;
  StudyUI.fileToJpegDataURL = fileToJpegDataURL;
  StudyUI.initPasswordDialog = initPasswordDialog;
  StudyUI.initDialogs = initDialogs;
  StudyUI.showFormError = showFormError;
  StudyUI.toggleDialog = toggleDialog;
  StudyUI.encodeHeaderText = encodeHeaderText;
  StudyUI.openVideo = openVideo;

  window.StudyUI = StudyUI;
})();
