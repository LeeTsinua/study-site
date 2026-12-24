(function () {
  "use strict";

  const UI = window.StudyUI;
  let currentTab = "pending";
  let listItems = [];
  let listTimer = null;
  let reviewTimer = null;
  let currentReviewId = null;
  let currentReviewStatus = null;
  let credentialsUsername = "";
  let credentialsPassword = "";
  let credentialsTitle = "学生登录信息";
  let videoUploading = false;
  let teacherVideos = [];

  function get(id) {
    return document.getElementById(id);
  }

  function clearListTimer() {
    clearTimeout(listTimer);
    listTimer = null;
  }

  function clearReviewTimer() {
    clearTimeout(reviewTimer);
    reviewTimer = null;
  }

  function updateUrl(params) {
    const url = new URL(window.location.href);
    Object.keys(params).forEach(function (key) {
      const value = params[key];
      if (value === null || value === undefined || value === "") {
        url.searchParams.delete(key);
      } else {
        url.searchParams.set(key, value);
      }
    });
    window.history.replaceState({}, "", url.pathname + url.search);
  }

  // ---------- Summary and tabs ----------

  async function loadSummary() {
    try {
      const data = await UI.api("/api/teacher/summary");
      const pending = data.pending || 0;
      const approved = data.approved || 0;
      const students = data.students || 0;
      const pendingRegistrations = data.pending_registrations || 0;
      const videos = data.videos || 0;
      const total = data.total || pending + approved;
      setText("stat-pending", String(pending));
      setText("stat-approved", String(approved));
      setText("stat-students", String(students));
      setText("stat-registrations", String(pendingRegistrations));
      setText("tab-pending-count", String(pending));
      setText("tab-approved-count", String(approved));
      setText("tab-all-count", String(total));
      setText("tab-videos-count", String(videos));
      setText("tab-students-count", String(students));
    } catch (error) {
      if (error.status !== 401) UI.showToast(error.message, "error");
    }
  }

  function setText(id, text) {
    const element = get(id);
    if (element) element.textContent = text;
  }

  function setActiveTab(tab) {
    currentTab = tab;
    document.querySelectorAll(".tab[data-tab]").forEach(function (button) {
      button.setAttribute("aria-selected", button.dataset.tab === tab ? "true" : "false");
    });
    const listSection = get("teacher-list-section");
    const studentsPanel = get("students-panel");
    const videosPanel = get("videos-panel");
    if (listSection) listSection.hidden = tab === "students" || tab === "videos";
    if (studentsPanel) studentsPanel.hidden = tab !== "students";
    if (videosPanel) videosPanel.hidden = tab !== "videos";
    clearListTimer();
    if (tab === "students") {
      loadStudents();
      loadRegistrations();
    } else if (tab === "videos") {
      loadVideos();
      loadVideoSubmissionOptions();
    } else {
      loadList();
    }
  }

  function bindTabs() {
    document.querySelectorAll(".tab[data-tab]").forEach(function (button) {
      button.addEventListener("click", function () {
        const tab = button.dataset.tab;
        if (!tab || tab === currentTab) return;
        updateUrl({ tab: tab, submission: null });
        setActiveTab(tab);
      });
    });
  }

  // ---------- Submission list ----------

  function renderList(items) {
    listItems = items;
    const list = get("teacher-list");
    const empty = get("teacher-empty");
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      if (empty) {
        empty.hidden = false;
        empty.textContent =
          currentTab === "pending"
            ? "目前没有待审核的题目。学生上传后会出现在这里。"
            : currentTab === "approved"
            ? "还没有已发布的题目。"
            : "还没有学生上传的题目。";
      }
      return;
    }
    if (empty) empty.hidden = true;
    items.forEach(function (item) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "submission-card";
      card.setAttribute(
        "aria-label",
        (currentTab === "pending" ? "审核题目：" : "查看题目：") + (item.title || "")
      );
      card.addEventListener("click", function () {
        openReview(item.id);
      });

      const thumb = UI.createElement("span", "mini-thumb");
      if (item.image_url) {
        const image = document.createElement("img");
        image.src = item.image_url;
        image.alt = "";
        image.loading = "lazy";
        thumb.appendChild(image);
      } else {
        thumb.textContent = "题";
      }

      const main = UI.createElement("span", "submission-main");
      const title = UI.createElement("span", "submission-title", item.title || "题目");
      const meta = UI.createElement("span", "submission-meta");
      meta.appendChild(UI.makeStatusBadge(item.status));
      meta.appendChild(
        UI.createElement(
          "span",
          "",
          (item.student && (item.student.display_name || item.student.username)) || "学生"
        )
      );
      meta.appendChild(UI.createElement("span", "", UI.formatDate(item.created_at)));
      if (item.subject) meta.appendChild(UI.createElement("span", "tag soft", item.subject));
      if (item.grade) meta.appendChild(UI.createElement("span", "tag soft", item.grade));
      main.appendChild(title);
      main.appendChild(meta);

      const side = UI.createElement("span", "submission-side");
      const action = currentTab === "pending" ? "审核" : "编辑";
      side.appendChild(UI.createElement("span", "small muted", action));
      card.appendChild(thumb);
      card.appendChild(main);
      card.appendChild(side);
      list.appendChild(card);
    });
  }

  async function loadList() {
    if (currentTab === "students" || currentTab === "videos") return;
    clearListTimer();
    try {
      const data = await UI.api(
        "/api/teacher/submissions?status=" + encodeURIComponent(currentTab)
      );
      const items = data.submissions || [];
      renderList(items);
      if (items.some(function (item) {
        return item.status === "queued" || item.status === "processing";
      })) {
        listTimer = window.setTimeout(function () {
          loadList();
          loadSummary();
        }, 5000);
      }
      loadSummary();
    } catch (error) {
      if (error.status !== 401) UI.showToast(error.message || "加载题目失败", "error");
    }
  }

  // ---------- Students ----------

  function renderStudents(items) {
    const list = get("student-list");
    const empty = get("student-empty");
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    items.forEach(function (student) {
      const row = UI.createElement("div", "student-item");
      const left = document.createElement("div");
      left.appendChild(UI.createElement("div", "student-name", student.display_name));
      const meta = UI.createElement("div", "submission-meta");
      meta.appendChild(UI.createElement("span", "", "用户名 " + student.username));
      meta.appendChild(UI.createElement("span", "", student.submission_count + " 道题"));
      meta.appendChild(UI.createElement("span", "", "创建于 " + UI.formatDate(student.created_at)));
      left.appendChild(meta);

      const resetButton = document.createElement("button");
      resetButton.type = "button";
      resetButton.className = "btn btn-sm";
      resetButton.textContent = "重置密码";
      resetButton.addEventListener("click", function () {
        resetStudentPassword(student);
      });
      row.appendChild(left);
      row.appendChild(resetButton);
      list.appendChild(row);
    });
  }

  async function loadStudents() {
    try {
      const data = await UI.api("/api/teacher/students");
      renderStudents(data.students || []);
    } catch (error) {
      if (error.status !== 401) UI.showToast(error.message || "加载学生失败", "error");
    }
  }

  function renderRegistrations(items) {
    const list = get("registration-list");
    const empty = get("registration-empty");
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    items.forEach(function (item) {
      const row = UI.createElement("div", "registration-item");
      const main = document.createElement("div");
      main.appendChild(UI.createElement("div", "student-name", item.display_name));
      const meta = UI.createElement("div", "submission-meta");
      meta.appendChild(UI.createElement("span", "", "用户名 " + item.username));
      meta.appendChild(
        UI.createElement("span", "", "申请于 " + UI.formatDate(item.created_at))
      );
      main.appendChild(meta);
      if (item.registration_note) {
        main.appendChild(
          UI.createElement("div", "registration-note", "备注：" + item.registration_note)
        );
      }
      const actions = UI.createElement("div", "registration-actions");
      const approve = document.createElement("button");
      approve.type = "button";
      approve.className = "btn btn-sm btn-primary";
      approve.textContent = "通过";
      approve.addEventListener("click", function () {
        decideRegistration(item, true, approve);
      });
      const reject = document.createElement("button");
      reject.type = "button";
      reject.className = "btn btn-sm btn-danger";
      reject.textContent = "拒绝";
      reject.addEventListener("click", function () {
        decideRegistration(item, false, reject);
      });
      actions.appendChild(approve);
      actions.appendChild(reject);
      row.appendChild(main);
      row.appendChild(actions);
      list.appendChild(row);
    });
  }

  async function loadRegistrations() {
    try {
      const data = await UI.api("/api/teacher/registrations");
      renderRegistrations(data.registrations || []);
    } catch (error) {
      if (error.status !== 401) {
        UI.showToast(error.message || "加载注册申请失败", "error");
      }
    }
  }

  async function decideRegistration(registration, approve, button) {
    if (
      !approve &&
      !window.confirm("确定拒绝 " + registration.display_name + " 的注册申请吗？")
    ) {
      return;
    }
    UI.setButtonBusy(button, true, approve ? "通过中…" : "拒绝中…");
    try {
      await UI.api(
        "/api/teacher/registrations/" +
          registration.id +
          (approve ? "/approve" : "/reject"),
        { method: "POST", body: {} }
      );
      UI.showToast(approve ? "已通过注册，学生现在可以登录" : "已拒绝注册", "success");
      await loadRegistrations();
      await loadStudents();
      await loadSummary();
    } catch (error) {
      UI.showToast(error.message, "error");
      UI.setButtonBusy(button, false);
    }
  }

  async function resetStudentPassword(student) {
    if (!window.confirm("确定要重置 " + student.display_name + " 的密码吗？学生当前登录会失效。")) {
      return;
    }
    try {
      const data = await UI.api(
        "/api/teacher/students/" + student.id + "/reset-password",
        { method: "POST", body: {} }
      );
      showCredentials(
        "新密码已生成",
        student.username,
        data.password,
        "请把新密码交给学生，并提醒学生登录后修改密码。"
      );
      UI.showToast("学生密码已重置", "success");
    } catch (error) {
      UI.showToast(error.message, "error");
    }
  }

  // ---------- Videos ----------

  function formatFileSize(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return value + " B";
    if (value < 1024 * 1024) return (value / 1024).toFixed(1) + " KB";
    if (value < 1024 * 1024 * 1024) {
      return (value / 1024 / 1024).toFixed(1) + " MB";
    }
    return (value / 1024 / 1024 / 1024).toFixed(2) + " GB";
  }

  function getVideoMime(file) {
    const allowed = [
      "video/mp4",
      "video/webm",
      "video/quicktime",
      "video/x-m4v",
    ];
    if (file.type && allowed.indexOf(file.type) !== -1) return file.type;
    const name = (file.name || "").toLowerCase();
    if (name.endsWith(".mp4")) return "video/mp4";
    if (name.endsWith(".webm")) return "video/webm";
    if (name.endsWith(".mov")) return "video/quicktime";
    if (name.endsWith(".m4v")) return "video/x-m4v";
    return "";
  }

  function renderTeacherVideos(items) {
    teacherVideos = items;
    const list = get("video-list");
    const empty = get("video-empty");
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    items.forEach(function (video) {
      const card = UI.createElement("div", "video-card");
      const main = UI.createElement("div", "video-card-main");
      main.appendChild(UI.createElement("h3", "video-card-title", video.title || "讲解视频"));
      if (video.description) {
        main.appendChild(
          UI.createElement("div", "video-card-desc", video.description)
        );
      }
      const meta = UI.createElement("div", "submission-meta");
      meta.appendChild(UI.createElement("span", "", UI.formatDate(video.created_at)));
      meta.appendChild(UI.createElement("span", "", formatFileSize(video.size)));
      meta.appendChild(
        UI.createElement(
          "span",
          "tag soft",
          video.student_id
            ? "仅 " + (video.student_display_name || "指定学生") + " 可见"
            : "所有学生可见"
        )
      );
      if (video.submission_title) {
        meta.appendChild(
          UI.createElement("span", "tag soft", "关联：" + video.submission_title)
        );
      }
      main.appendChild(meta);
      const actions = UI.createElement("div", "video-card-actions");
      const play = document.createElement("button");
      play.type = "button";
      play.className = "btn btn-sm btn-primary";
      play.textContent = "播放";
      play.addEventListener("click", function () {
        UI.openVideo(video);
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "btn btn-sm btn-danger";
      remove.textContent = "删除";
      remove.addEventListener("click", function () {
        deleteTeacherVideo(video, remove);
      });
      actions.appendChild(play);
      actions.appendChild(remove);
      card.appendChild(main);
      card.appendChild(actions);
      list.appendChild(card);
    });
  }

  async function loadVideos() {
    if (currentTab !== "videos" || videoUploading) return;
    try {
      const data = await UI.api("/api/teacher/videos");
      renderTeacherVideos(data.videos || []);
    } catch (error) {
      if (error.status !== 401) {
        UI.showToast(error.message || "加载视频失败", "error");
      }
    }
  }

  async function loadVideoSubmissionOptions() {
    const select = get("video-submission");
    if (!select) return;
    try {
      const data = await UI.api("/api/teacher/submissions?status=all");
      const previous = select.value;
      select.replaceChildren();
      const allOption = document.createElement("option");
      allOption.value = "";
      allOption.textContent = "不关联（所有学生可见）";
      select.appendChild(allOption);
      (data.submissions || []).forEach(function (item) {
        const option = document.createElement("option");
        option.value = item.id;
        const studentName =
          (item.student && (item.student.display_name || item.student.username)) ||
          "学生";
        option.textContent = studentName + " · " + (item.title || "题目");
        select.appendChild(option);
      });
      if (
        previous &&
        Array.prototype.some.call(select.options, function (option) {
          return option.value === previous;
        })
      ) {
        select.value = previous;
      }
    } catch (error) {
      if (error.status !== 401) {
        UI.showToast(error.message || "加载题目列表失败", "error");
      }
    }
  }

  async function deleteTeacherVideo(video, button) {
    if (!window.confirm("确定删除视频「" + video.title + "」吗？删除后学生将无法观看。")) {
      return;
    }
    UI.setButtonBusy(button, true, "删除中…");
    try {
      await UI.api(
        "/api/teacher/videos/" + encodeURIComponent(video.id) + "/delete",
        { method: "POST", body: {} }
      );
      UI.showToast("视频已删除", "success");
      await loadVideos();
      await loadSummary();
    } catch (error) {
      UI.showToast(error.message, "error");
      UI.setButtonBusy(button, false);
    }
  }

  function bindVideoPanel() {
    const form = get("video-upload-form");
    if (!form) return;
    const fileInput = get("video-file");
    const titleInput = get("video-title");
    const descriptionInput = get("video-description");
    const submissionSelect = get("video-submission");
    const errorBox = get("video-upload-error");
    const progress = get("video-progress");
    const progressText = get("video-progress-text");
    const submit = get("video-upload-submit");
    const refresh = get("video-refresh");

    if (refresh) {
      refresh.addEventListener("click", function () {
        loadVideos();
        loadVideoSubmissionOptions();
      });
    }

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      if (errorBox) {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }
      if (videoUploading) return;
      const file = fileInput.files && fileInput.files[0];
      const title = (titleInput.value || "").trim();
      const description = (descriptionInput.value || "").trim();
      const submissionId = submissionSelect.value || "";
      if (!file) {
        UI.showFormError(errorBox, "请选择视频文件");
        return;
      }
      if (!title) {
        UI.showFormError(errorBox, "请填写视频标题");
        return;
      }
      if (title.length > 120) {
        UI.showFormError(errorBox, "视频标题请不要超过 120 字");
        return;
      }
      if (description.length > 2000) {
        UI.showFormError(errorBox, "视频说明请不要超过 2000 字");
        return;
      }
      if (file.size > 300 * 1024 * 1024) {
        UI.showFormError(errorBox, "视频请不要超过 300MB");
        return;
      }
      const mime = getVideoMime(file);
      if (!mime) {
        UI.showFormError(errorBox, "仅支持 MP4、WebM 或 MOV 视频");
        return;
      }

      videoUploading = true;
      UI.setButtonBusy(submit, true, "上传中…");
      if (progress) {
        progress.hidden = false;
        progress.value = 0;
      }
      if (progressText) {
        progressText.hidden = false;
        progressText.textContent = "准备上传…";
      }

      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/teacher/videos", true);
      xhr.setRequestHeader("Content-Type", mime);
      xhr.setRequestHeader("X-Video-Title", UI.encodeHeaderText(title));
      xhr.setRequestHeader("X-Video-Description", UI.encodeHeaderText(description));
      xhr.setRequestHeader("X-Video-Filename", UI.encodeHeaderText(file.name || "video"));
      if (submissionId) {
        xhr.setRequestHeader("X-Submission-Id", submissionId);
      }

      function finishUpload() {
        videoUploading = false;
        UI.setButtonBusy(submit, false);
        if (progress) progress.hidden = true;
        if (progressText) progressText.hidden = true;
      }

      function failUpload(message) {
        finishUpload();
        UI.showFormError(errorBox, message);
      }

      xhr.upload.onprogress = function (uploadEvent) {
        if (!uploadEvent.lengthComputable) return;
        const percent = Math.max(
          0,
          Math.min(100, Math.round((uploadEvent.loaded / uploadEvent.total) * 100))
        );
        if (progress) progress.value = percent;
        if (progressText) {
          progressText.textContent =
            "已上传 " +
            formatFileSize(uploadEvent.loaded) +
            " / " +
            formatFileSize(uploadEvent.total) +
            "（" +
            percent +
            "%）";
        }
      };

      xhr.onload = function () {
        if (xhr.status >= 200 && xhr.status < 300) {
          finishUpload();
          form.reset();
          if (submissionSelect) submissionSelect.value = "";
          UI.showToast("视频已上传", "success");
          loadSummary();
          loadVideos();
          loadVideoSubmissionOptions();
          return;
        }
        let message = "上传失败（" + xhr.status + "）";
        try {
          const data = JSON.parse(xhr.responseText || "{}");
          if (data && data.error) message = data.error;
        } catch (error) {
          // The proxy may return HTML for errors such as 413.
        }
        if (xhr.status === 401) {
          window.location.href = "/login";
          return;
        }
        failUpload(message);
      };

      xhr.onerror = function () {
        failUpload("上传失败，请检查网络后重试");
      };
      xhr.onabort = function () {
        failUpload("上传已取消");
      };
      xhr.send(file);
    });
  }

  function bindStudentCreate() {
    const form = get("student-create-form");
    const errorBox = get("student-create-error");
    const submit = get("student-create-submit");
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
      if (!username || !displayName) {
        UI.showFormError(errorBox, "请填写用户名和显示名称");
        return;
      }
      UI.setButtonBusy(submit, true, "创建中…");
      try {
        const data = await UI.api("/api/teacher/students", {
          method: "POST",
          body: {
            username: username,
            display_name: displayName,
            password: password || null,
          },
        });
        form.reset();
        showCredentials(
          "学生账号已创建",
          data.student.username,
          data.password || password,
          "请把登录信息交给学生。学生首次登录后建议修改密码。"
        );
        await loadStudents();
        await loadSummary();
      } catch (error) {
        UI.showFormError(errorBox, error.message);
      } finally {
        UI.setButtonBusy(submit, false);
      }
    });
  }

  // ---------- Credentials dialog ----------

  function showCredentials(title, username, password, note) {
    credentialsTitle = title || "学生登录信息";
    credentialsUsername = username || "";
    credentialsPassword = password || "";
    setText("credentials-title", credentialsTitle);
    setText("credentials-username", credentialsUsername);
    setText("credentials-note", note || "");
    const passwordRow = get("credentials-password-row");
    const passwordValue = get("credentials-password");
    if (passwordRow && passwordValue) {
      if (credentialsPassword) {
        passwordRow.hidden = false;
        passwordValue.textContent = credentialsPassword;
      } else {
        passwordRow.hidden = true;
        passwordValue.textContent = "";
      }
    }
    UI.openDialog(get("credentials-dialog"));
  }

  function bindCredentialsDialog() {
    const copyButton = get("credentials-copy");
    if (!copyButton) return;
    copyButton.addEventListener("click", async function () {
      let text = "用户名: " + credentialsUsername;
      if (credentialsPassword) text += "\n密码: " + credentialsPassword;
      try {
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(text);
        } else {
          const area = document.createElement("textarea");
          area.value = text;
          area.setAttribute("readonly", "");
          area.style.position = "fixed";
          area.style.left = "-9999px";
          document.body.appendChild(area);
          area.select();
          document.execCommand("copy");
          area.remove();
        }
        copyButton.textContent = "已复制";
        window.setTimeout(function () {
          copyButton.textContent = "复制登录信息";
        }, 1600);
      } catch (error) {
        copyButton.textContent = "复制失败";
        window.setTimeout(function () {
          copyButton.textContent = "复制登录信息";
        }, 1800);
      }
    });
  }

  // ---------- Review dialog ----------

  function setReviewDisabled(disabled) {
    const form = get("review-form");
    if (!form) return;
    form.querySelectorAll("input, textarea, select, button").forEach(function (element) {
      element.disabled = disabled;
    });
  }

  function updateVariantNumbers() {
    const cards = document.querySelectorAll("#review-variants .variant-edit-card");
    cards.forEach(function (card, index) {
      const title = card.querySelector(".variant-edit-title");
      if (title) title.textContent = "变式题 " + (index + 1);
    });
  }

  function createVariantEditor(variant) {
    const value = variant || {};
    const card = UI.createElement("div", "variant-edit-card");
    const head = UI.createElement("div", "variant-edit-head");
    const title = UI.createElement("span", "variant-edit-title", "变式题");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "btn btn-sm btn-ghost";
    remove.textContent = "删除";
    remove.addEventListener("click", function () {
      card.remove();
      updateVariantNumbers();
    });
    head.appendChild(title);
    head.appendChild(remove);
    card.appendChild(head);

    function addTextArea(labelText, className, value, rows) {
      const field = UI.createElement("div", "field");
      const label = UI.createElement("label", "", labelText);
      const area = document.createElement("textarea");
      area.className = className;
      area.rows = rows || 2;
      area.value = value || "";
      field.appendChild(label);
      field.appendChild(area);
      card.appendChild(field);
      return area;
    }

    addTextArea("题目", "variant-question", value.question, 2);
    addTextArea("答案", "variant-answer-input", value.answer, 2);
    addTextArea("解析", "variant-explanation", value.explanation, 2);
    return card;
  }

  function renderEditableVariants(variants) {
    const container = get("review-variants");
    if (!container) return;
    container.replaceChildren();
    (variants || []).forEach(function (variant) {
      container.appendChild(createVariantEditor(variant));
    });
    updateVariantNumbers();
  }

  function collectReviewContent() {
    const variants = [];
    document.querySelectorAll("#review-variants .variant-edit-card").forEach(function (card) {
      const question = card.querySelector(".variant-question").value.trim();
      const answer = card.querySelector(".variant-answer-input").value.trim();
      const explanation = card.querySelector(".variant-explanation").value.trim();
      if (question || answer || explanation) {
        variants.push({ question: question, answer: answer, explanation: explanation });
      }
    });
    const points = (get("review-knowledge").value || "")
      .split(/[,，、;；]+/)
      .map(function (item) { return item.trim(); })
      .filter(Boolean);
    return {
      recognized_text: get("review-recognized").value.trim(),
      subject: get("review-subject").value.trim(),
      grade: get("review-grade").value.trim(),
      knowledge_points: points,
      difficulty: parseInt(get("review-difficulty").value, 10) || 3,
      error_type: get("review-error").value.trim(),
      final_answer: get("review-answer").value.trim(),
      solution: get("review-solution").value.trim(),
      variants: variants,
      uncertainty: get("review-uncertainty").value.trim(),
    };
  }

  function fillReview(submission) {
    const content = submission.content || submission.ai || {};
    get("review-recognized").value = content.recognized_text || "";
    get("review-subject").value = content.subject || "";
    get("review-grade").value = content.grade || "";
    get("review-knowledge").value = (content.knowledge_points || []).join("、");
    get("review-difficulty").value = String(content.difficulty || 3);
    get("review-error").value = content.error_type || "";
    get("review-answer").value = content.final_answer || "";
    get("review-solution").value = content.solution || "";
    get("review-uncertainty").value = content.uncertainty || "";
    get("review-comment").value = submission.teacher_comment || "";
    renderEditableVariants(content.variants || []);
  }

  function scheduleReviewPoll(id) {
    clearReviewTimer();
    reviewTimer = window.setTimeout(async function () {
      const dialog = get("review-dialog");
      if (!dialog || !dialog.open || currentReviewId !== id) return;
      try {
        const data = await UI.api(
          "/api/teacher/submissions/" + encodeURIComponent(id)
        );
        if (currentReviewId !== id) return;
        renderReview(data.submission, true);
        if (data.submission.status !== "queued" && data.submission.status !== "processing") {
          loadList();
          loadSummary();
        }
      } catch (error) {
        if (currentReviewId === id) scheduleReviewPoll(id);
      }
    }, 3000);
  }

  function renderReview(submission, keepOpen) {
    currentReviewStatus = submission.status;
    const content = submission.content || submission.ai || {};
    const title = get("review-title");
    const statusWrap = get("review-status");
    const student = get("review-student");
    const created = get("review-created");
    const imageLink = get("review-image-link");
    const image = get("review-image");
    const noteWrap = get("review-student-note-wrap");
    const note = get("review-student-note");
    const processing = get("review-processing");
    const aiError = get("review-ai-error");
    const formError = get("review-form-error");
    const saveButton = get("review-save");
    const publishButton = get("review-publish");
    const regenerateButton = get("review-regenerate");
    const form = get("review-form");

    if (title) {
      if (submission.status === "queued" || submission.status === "processing") {
        title.textContent = "AI 处理中";
      } else if (submission.status === "ai_failed") {
        title.textContent = "AI 处理失败";
      } else if (submission.status === "approved") {
        title.textContent = "编辑已发布题目";
      } else {
        title.textContent = "审核题目";
      }
    }
    if (statusWrap) {
      statusWrap.replaceChildren();
      statusWrap.appendChild(UI.makeStatusBadge(submission.status));
    }
    if (student) {
      student.textContent =
        (submission.student.display_name || submission.student.username) +
        "（" + submission.student.username + "）";
    }
    if (created) created.textContent = UI.formatDate(submission.created_at);
    if (imageLink) imageLink.href = submission.image_url;
    if (image) {
      image.src = submission.image_url;
      image.alt = "学生上传的题目图片";
    }
    if (noteWrap && note) {
      if (submission.student_note) {
        noteWrap.hidden = false;
        note.textContent = submission.student_note;
      } else {
        noteWrap.hidden = true;
      }
    }
    if (processing) {
      processing.hidden = !(
        submission.status === "queued" || submission.status === "processing"
      );
    }
    if (aiError) {
      if (submission.ai_error) {
        aiError.hidden = false;
        aiError.textContent = submission.ai_error;
      } else {
        aiError.hidden = true;
        aiError.textContent = "";
      }
    }
    if (formError) {
      formError.hidden = true;
      formError.textContent = "";
    }
    fillReview(submission);

    const busy = submission.status === "queued" || submission.status === "processing";
    if (form) {
      setReviewDisabled(busy);
    }
    if (saveButton) {
      saveButton.textContent =
        submission.status === "approved" ? "保存修改" : "保存草稿";
    }
    if (publishButton) {
      publishButton.textContent =
        submission.status === "approved" ? "发布更新" : "通过并发布";
    }
    if (regenerateButton) {
      regenerateButton.disabled = busy;
      regenerateButton.textContent = "重新生成 AI 稿";
    }
    if (busy) scheduleReviewPoll(submission.id);
    else clearReviewTimer();
    if (keepOpen && submission.status === "pending_review") {
      UI.showToast("AI 已生成新稿，请继续审核", "success");
    }
  }

  async function openReview(id) {
    clearReviewTimer();
    currentReviewId = id;
    const dialog = get("review-dialog");
    try {
      const data = await UI.api("/api/teacher/submissions/" + encodeURIComponent(id));
      if (currentReviewId !== id) return;
      updateUrl({ submission: id });
      UI.openDialog(dialog);
      renderReview(data.submission, false);
    } catch (error) {
      currentReviewId = null;
      UI.showToast(error.message || "加载题目失败", "error");
    }
  }

  async function submitReview(action, button) {
    if (!currentReviewId) return;
    const errorBox = get("review-form-error");
    if (errorBox) {
      errorBox.hidden = true;
      errorBox.textContent = "";
    }
    const content = collectReviewContent();
    if (action === "publish") {
      if (!content.recognized_text) {
        UI.showFormError(errorBox, "请先填写题目识别内容");
        return;
      }
      if (!content.final_answer) {
        UI.showFormError(errorBox, "请先填写最终答案");
        return;
      }
      if (!content.solution) {
        UI.showFormError(errorBox, "请先填写解答步骤");
        return;
      }
    }
    UI.setButtonBusy(button, true, action === "publish" ? "发布中…" : "保存中…");
    setReviewDisabled(true);
    try {
      await UI.api(
        "/api/teacher/submissions/" + encodeURIComponent(currentReviewId) + "/review",
        {
          method: "POST",
          body: {
            content: content,
            teacher_comment: get("review-comment").value.trim(),
            action: action,
          },
        }
      );
      UI.closeDialog(get("review-dialog"));
      UI.showToast(
        action === "publish" ? "已发布给学生" : "已保存",
        "success"
      );
      await loadList();
      await loadSummary();
    } catch (error) {
      UI.showFormError(errorBox, error.message);
    } finally {
      UI.setButtonBusy(button, false);
      if (currentReviewStatus === "queued" || currentReviewStatus === "processing") {
        setReviewDisabled(true);
      } else {
        setReviewDisabled(false);
      }
    }
  }

  async function regenerateReview(button) {
    if (!currentReviewId || !currentReviewStatus) return;
    if (["queued", "processing"].indexOf(currentReviewStatus) !== -1) return;
    const message =
      currentReviewStatus === "approved"
        ? "重新生成会让这道题暂时下线并丢弃当前编辑内容，确定继续吗？"
        : "重新生成会丢弃当前 AI 稿和老师编辑内容，确定继续吗？";
    if (!window.confirm(message)) return;
    UI.setButtonBusy(button, true, "提交中…");
    setReviewDisabled(true);
    try {
      await UI.api(
        "/api/teacher/submissions/" +
          encodeURIComponent(currentReviewId) +
          "/regenerate",
        { method: "POST", body: {} }
      );
      UI.closeDialog(get("review-dialog"));
      UI.showToast("已重新提交给 AI，请稍候查看", "success");
      await loadList();
      await loadSummary();
    } catch (error) {
      UI.showFormError(get("review-form-error"), error.message);
      UI.setButtonBusy(button, false);
      setReviewDisabled(false);
    }
  }

  function bindReviewDialog() {
    const dialog = get("review-dialog");
    if (!dialog) return;
    const form = get("review-form");
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
      });
    }
    dialog.addEventListener("close", function () {
      currentReviewId = null;
      currentReviewStatus = null;
      clearReviewTimer();
      updateUrl({ submission: null });
    });
    const saveButton = get("review-save");
    const publishButton = get("review-publish");
    const regenerateButton = get("review-regenerate");
    const addVariantButton = get("review-add-variant");
    if (saveButton) {
      saveButton.addEventListener("click", function () {
        submitReview("save", saveButton);
      });
    }
    if (publishButton) {
      publishButton.addEventListener("click", function () {
        submitReview("publish", publishButton);
      });
    }
    if (regenerateButton) {
      regenerateButton.addEventListener("click", function () {
        regenerateReview(regenerateButton);
      });
    }
    if (addVariantButton) {
      addVariantButton.addEventListener("click", function () {
        const container = get("review-variants");
        if (!container) return;
        const card = createVariantEditor({});
        container.appendChild(card);
        updateVariantNumbers();
        card.scrollIntoView({ block: "nearest", behavior: "smooth" });
      });
    }
  }

  function bindRefresh() {
    const button = get("teacher-refresh");
    if (!button) return;
    button.addEventListener("click", function () {
      loadSummary();
      if (currentTab === "students") {
        loadStudents();
        loadRegistrations();
      } else if (currentTab === "videos") {
        loadVideos();
        loadVideoSubmissionOptions();
      } else {
        loadList();
      }
    });
  }

  async function init() {
    const user = await UI.requireRole("teacher");
    if (!user) return;
    bindTabs();
    bindStudentCreate();
    bindCredentialsDialog();
    bindReviewDialog();
    bindVideoPanel();
    bindRefresh();

    const url = new URL(window.location.href);
    const requestedTab = url.searchParams.get("tab");
    const allowedTabs = ["pending", "approved", "all", "videos", "students"];
    currentTab = allowedTabs.indexOf(requestedTab) !== -1 ? requestedTab : "pending";
    setTimeout(function () {
      document.querySelectorAll(".tab[data-tab]").forEach(function (button) {
        button.setAttribute(
          "aria-selected",
          button.dataset.tab === currentTab ? "true" : "false"
        );
      });
      const listSection = get("teacher-list-section");
      const studentsPanel = get("students-panel");
      const videosPanel = get("videos-panel");
      if (listSection) {
        listSection.hidden = currentTab === "students" || currentTab === "videos";
      }
      if (studentsPanel) studentsPanel.hidden = currentTab !== "students";
      if (videosPanel) videosPanel.hidden = currentTab !== "videos";
    }, 0);

    await loadSummary();
    if (currentTab === "students") {
      await loadStudents();
      await loadRegistrations();
    } else if (currentTab === "videos") {
      await loadVideos();
      await loadVideoSubmissionOptions();
    } else {
      await loadList();
    }

    window.setInterval(function () {
      if (document.hidden) return;
      loadSummary();
      if (currentTab === "students") loadRegistrations();
      if (currentTab === "videos" && !videoUploading) loadVideos();
    }, 15000);

    const submissionId = url.searchParams.get("submission");
    if (submissionId) openReview(submissionId);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
