(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    const UI = window.StudyUI;
    const form = document.getElementById("login-form");
    const errorBox = document.getElementById("login-error");
    const submit = document.getElementById("login-submit");
    if (!form) return;

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      if (errorBox) {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }
      const username = form.elements.username.value.trim();
      const password = form.elements.password.value;
      if (!username || !password) {
        UI.showFormError(errorBox, "请输入用户名和密码");
        return;
      }
      UI.setButtonBusy(submit, true, "登录中…");
      try {
        const data = await UI.api("/api/auth/login", {
          method: "POST",
          body: { username: username, password: password },
          redirectOn401: false,
        });
        const role = data.user.role;
        window.location.href = role === "teacher" ? "/teacher" : "/student";
      } catch (error) {
        UI.showFormError(errorBox, error.message);
        UI.setButtonBusy(submit, false);
      }
    });
  });
})();
