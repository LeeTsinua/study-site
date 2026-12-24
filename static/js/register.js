(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    const UI = window.StudyUI;
    const form = document.getElementById("register-form");
    const errorBox = document.getElementById("register-error");
    const submit = document.getElementById("register-submit");
    const success = document.getElementById("register-success");
    if (!form) return;

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }
      const username = form.elements.username.value.trim();
      const displayName = form.elements.display_name.value.trim();
      const password = form.elements.password.value;
      const confirm = form.elements.confirm_password.value;
      const note = (form.elements.note.value || "").trim();
      if (!username || !displayName) {
        UI.showFormError(errorBox, "请填写用户名和显示名称");
        return;
      }
      if (!password || password.length < 8) {
        UI.showFormError(errorBox, "密码至少需要 8 位");
        return;
      }
      if (password !== confirm) {
        UI.showFormError(errorBox, "两次输入的密码不一致");
        return;
      }
      if (note.length > 500) {
        UI.showFormError(errorBox, "备注请不要超过 500 字");
        return;
      }
      UI.setButtonBusy(submit, true, "提交中…");
      try {
        await UI.api("/api/auth/register", {
          method: "POST",
          redirectOn401: false,
          body: {
            username: username,
            display_name: displayName,
            password: password,
            note: note,
          },
        });
        form.hidden = true;
        if (success) {
          success.hidden = false;
          success.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }
      } catch (error) {
        UI.showFormError(errorBox, error.message);
      } finally {
        UI.setButtonBusy(submit, false);
      }
    });
  });
})();
