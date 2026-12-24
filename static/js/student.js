(function () {
  "use strict";

  const UI = window.StudyUI;
  let selectedDataUrl = null;
  let listTimer = null;
  let detailTimer = null;
  let currentDetailId = null;
  let listItems = [];

  function get(id) {
    return document.getElementById(id);
  }

  function bindUpload() {
    const form = get("upload-form");
    const fileInput = get("file-input");
    const pickButton = get("pick-btn");
    const uploadZone = get("upload-zone");
    const previewWrap = get("preview-wrap");
    const previewImage = get("preview-image");
    const removeButton = get("remove-image");
    const noteInput = get("note-input");
    const submitButton = get("upload-submit");
    const errorBox = get("upload-error");
    if (!form || !fileInput || !pickButton) return;

    submitButton.disabled = true;

    function clearError() {
      if (errorBox) {
        errorBox.hidden = true;
        errorBox.textContent = "";
      }
    }

    async function handleFile(file) {
      clearError();
      if (!file) return;
      UI.setButtonBusy(pickButton, true, "处理图片…");
      try {
        const dataUrl = await UI.fileToJpegDataURL(file);
        selectedDataUrl = dataUrl;
        previewImage.src = dataUrl;
        previewWrap.hidden = false;
        uploadZone.hidden = true;
        submitButton.disabled = false;
      } catch (error) {
        selectedDataUrl = null;
        previewImage.removeAttribute("src");
        previewWrap.hidden = true;
        uploadZone.hidden = false;
        submitButton.disabled = true;
        UI.showFormError(errorBox, error.message);
      } finally {
        UI.setButtonBusy(pickButton, false);
      }
    }

    pickButton.addEventListener("click", function () {
      fileInput.click();
    });

    fileInput.addEventListener("change", function () {
      const file = fileInput.files && fileInput.files[0];
      fileInput.value = "";
      if (file) handleFile(file);
    });

    ["dragenter", "dragover"].forEach(function (eventName) {
      uploadZone.addEventListener(eventName, function (event) {
        event.preventDefault();
        event.stopPropagation();
        uploadZone.classList.add("dragging");
      });
    });

    ["dragleave", "drop"].forEach(function (eventName) {
      uploadZone.addEventListener(eventName, function (event) {
        event.preventDefault();
        event.stopPropagation();
        uploadZone.classList.remove("dragging");
      });
    });

    uploadZone.addEventListener("drop", function (event) {
      const file =
        event.dataTransfer &&
        event.dataTransfer.files &&
        event.dataTransfer.files[0];
      if (file) handleFile(file);
    });

    removeButton.addEventListener("click", function () {
      selectedDataUrl = null;
      previewImage.removeAttribute("src");
      previewWrap.hidden = true;
      uploadZone.hidden = false;
      submitButton.disabled = true;
      clearError();
    });

    form.addEventListener("submit", async function (event) {
      event.preventDefault();
      clearError();
      if (!selectedDataUrl) {
        UI.showFormError(errorBox, "请先拍照或选择一张题目图片");
        return;
      }
      const note = (noteInput.value || "").trim();
      if (note.length > 1000) {
        UI.showFormError(errorBox, "补充说明请不要超过 1000 字");
        return;
      }
      UI.setButtonBusy(submitButton, true, "提交中…");
      try {
        await UI.api("/api/student/submissions", {
          method: "POST",
          body: { image_data_url: selectedDataUrl, student_note: note },
        });
        selectedDataUrl = null;
        previewImage.removeAttribute("src");
        previewWrap.hidden = true;
        uploadZone.hidden = false;
        noteInput.value = "";
        UI.showToast("已提交，AI 正在整理，老师审核后会显示解答", "success");
        await loadSubmissions();
      } catch (error) {
        UI.showFormError(errorBox, error.message);
      } finally {
        UI.setButtonBusy(submitButton, false);
        submitButton.disabled = !selectedDataUrl;
      }
    });
  }

  function bindDialogs() {
    const detailDialog = get("detail-dialog");
    if (detailDialog) {
      detailDialog.addEventListener("close", function () {
        currentDetailId = null;
        clearTimeout(detailTimer);
        detailTimer = null;
        const url = new URL(window.location.href);
        url.searchParams.delete("submission");
        window.history.replaceState({}, "", url.pathname + url.search);
      });
    }
    const refreshButton = get("refresh-btn");
    if (refreshButton) {
      refreshButton.addEventListener("click", function () {
        loadSubmissions();
      });
    }
  }

  function renderSubmissions(items) {
    listItems = items;
    const list = get("submission-list");
    const empty = get("submission-empty");
    if (!list) return;
    list.replaceChildren();
    if (!items.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    items.forEach(function (item) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "submission-card";
      card.setAttribute("aria-label", "查看题目：" + (item.title || ""));
      card.addEventListener("click", function () {
        openDetail(item.id);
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
      meta.appendChild(UI.createElement("span", "", UI.formatDate(item.created_at)));
      if (item.subject) {
        meta.appendChild(UI.createElement("span", "tag soft", item.subject));
      }
      if (item.grade) {
        meta.appendChild(UI.createElement("span", "tag soft", item.grade));
      }
      main.appendChild(title);
      main.appendChild(meta);

      const side = UI.createElement("span", "submission-side");
      side.appendChild(UI.createElement("span", "small muted", "查看"));
      card.appendChild(thumb);
      card.appendChild(main);
      card.appendChild(side);
      list.appendChild(card);
    });
  }

  async function loadSubmissions() {
    clearTimeout(listTimer);
    listTimer = null;
    try {
      const data = await UI.api("/api/student/submissions");
      const items = data.submissions || [];
      renderSubmissions(items);
      if (items.some(function (item) { return item.status === "reviewing"; })) {
        listTimer = window.setTimeout(function () {
          loadSubmissions();
        }, 6000);
      }
    } catch (error) {
      if (error.status !== 401) {
        UI.showToast(error.message || "加载题目失败", "error");
      }
    }
  }

  function clearDetailTimer() {
    clearTimeout(detailTimer);
    detailTimer = null;
  }

  function buildVideoCard(video) {
    const card = UI.createElement("div", "video-card");
    const main = UI.createElement("div", "video-card-main");
    main.appendChild(UI.createElement("h3", "video-card-title", video.title || "讲解视频"));
    if (video.description) {
      main.appendChild(UI.createElement("div", "video-card-desc", video.description));
    }
    const meta = UI.createElement("div", "submission-meta");
    meta.appendChild(UI.createElement("span", "", UI.formatDate(video.created_at)));
    meta.appendChild(
      UI.createElement(
        "span",
        "tag soft",
        video.submission_id
          ? video.submission_title
            ? "关联：" + video.submission_title
            : "关联题目"
          : "通用讲解"
      )
    );
    main.appendChild(meta);
    const actions = UI.createElement("div", "video-card-actions");
    const play = document.createElement("button");
    play.type = "button";
    play.className = "btn btn-sm btn-primary";
    play.textContent = "播放";
    play.addEventListener("click", function () {
      UI.openVideo(video);
    });
    actions.appendChild(play);
    card.appendChild(main);
    card.appendChild(actions);
    return card;
  }

  function renderStudentVideoLibrary(videos) {
    const list = get("student-video-list");
    const empty = get("student-video-empty");
    if (!list) return;
    list.replaceChildren();
    if (!videos.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;
    videos.forEach(function (video) {
      list.appendChild(buildVideoCard(video));
    });
  }

  async function loadVideos() {
    try {
      const data = await UI.api("/api/student/videos");
      renderStudentVideoLibrary(data.videos || []);
    } catch (error) {
      if (error.status !== 401) {
        UI.showToast(error.message || "加载讲解视频失败", "error");
      }
    }
  }

  function bindStudentVideos() {
    const refresh = get("student-video-refresh");
    if (refresh) {
      refresh.addEventListener("click", loadVideos);
    }
  }

  function scheduleDetailPoll(id) {
    clearDetailTimer();
    detailTimer = window.setTimeout(async function () {
      const dialog = get("detail-dialog");
      if (!dialog || !dialog.open || currentDetailId !== id) return;
      try {
        const data = await UI.api("/api/student/submissions/" + encodeURIComponent(id));
        if (currentDetailId !== id) return;
        renderDetail(data.submission);
        if (data.submission.status === "approved") {
          loadSubmissions();
          loadVideos();
        }
      } catch (error) {
        if (currentDetailId === id) {
          scheduleDetailPoll(id);
        }
      }
    }, 4000);
  }

  function renderVariants(variants) {
    const container = get("detail-variants");
    if (!container) return;
    container.replaceChildren();
    if (!variants || !variants.length) {
      container.appendChild(
        UI.createElement("div", "empty-state", "老师暂未添加变式题")
      );
      return;
    }
    variants.forEach(function (variant, index) {
      const card = UI.createElement("div", "variant-card");
      card.appendChild(UI.createElement("span", "variant-index", "变式题 " + (index + 1)));
      const question = UI.createElement("div", "rich-text");
      UI.renderMath(question, variant.question || "");
      card.appendChild(question);

      const answer = UI.createElement("div", "variant-answer");
      answer.hidden = true;
      const answerLabel = UI.createElement("div", "field-label", "答案");
      const answerText = UI.createElement("div", "rich-text");
      UI.renderMath(answerText, variant.answer || "");
      const explanationLabel = UI.createElement("div", "field-label", "解析");
      const explanation = UI.createElement("div", "rich-text");
      UI.renderMath(explanation, variant.explanation || "");
      answer.appendChild(answerLabel);
      answer.appendChild(answerText);
      answer.appendChild(explanationLabel);
      answer.appendChild(explanation);

      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "btn btn-sm btn-ghost variant-toggle";
      toggle.textContent = "查看答案与解析";
      toggle.addEventListener("click", function () {
        answer.hidden = !answer.hidden;
        toggle.textContent = answer.hidden ? "查看答案与解析" : "收起答案与解析";
      });
      card.appendChild(toggle);
      card.appendChild(answer);
      container.appendChild(card);
    });
  }

  function renderDetail(submission) {
    const dialog = get("detail-dialog");
    if (!dialog) return;
    const title = get("detail-title");
    const statusWrap = get("detail-status");
    const imageLink = get("detail-image-link");
    const image = get("detail-image");
    const created = get("detail-created");
    const reviewedWrap = get("detail-reviewed-wrap");
    const reviewed = get("detail-reviewed");
    const noteWrap = get("detail-note-wrap");
    const note = get("detail-note");
    const reviewing = get("detail-reviewing");
    const content = get("detail-content");
    const recognized = get("detail-recognized");
    const subject = get("detail-subject");
    const grade = get("detail-grade");
    const difficulty = get("detail-difficulty");
    const tags = get("detail-tags");
    const errorWrap = get("detail-error-wrap");
    const errorText = get("detail-error");
    const answer = get("detail-answer");
    const solution = get("detail-solution");
    const variants = get("detail-variants");
    const commentWrap = get("detail-comment-wrap");
    const comment = get("detail-comment");
    const videosWrap = get("detail-videos-wrap");
    const videosContainer = get("detail-videos");

    if (title) title.textContent = submission.title || "题目详情";
    if (statusWrap) {
      statusWrap.replaceChildren();
      statusWrap.appendChild(UI.makeStatusBadge(submission.status));
    }
    if (imageLink) imageLink.href = submission.image_url;
    if (image) {
      image.src = submission.image_url;
      image.alt = "学生上传的题目图片";
    }
    if (created) created.textContent = UI.formatDate(submission.created_at);
    if (reviewedWrap && reviewed) {
      if (submission.reviewed_at) {
        reviewedWrap.hidden = false;
        reviewed.textContent = UI.formatDate(submission.reviewed_at);
      } else {
        reviewedWrap.hidden = true;
      }
    }
    if (noteWrap && note) {
      if (submission.student_note) {
        noteWrap.hidden = false;
        note.textContent = submission.student_note;
      } else {
        noteWrap.hidden = true;
      }
    }
    if (videosWrap && videosContainer) {
      const videos = submission.videos || [];
      videosContainer.replaceChildren();
      if (videos.length) {
        videosWrap.hidden = false;
        videos.forEach(function (video) {
          videosContainer.appendChild(buildVideoCard(video));
        });
      } else {
        videosWrap.hidden = true;
      }
    }

    if (submission.status === "approved" && content) {
      if (reviewing) reviewing.hidden = true;
      content.hidden = false;
      if (subject) subject.textContent = submission.subject || "未分类";
      if (grade) grade.textContent = submission.grade || "未标注";
      if (difficulty) difficulty.textContent = "难度 " + (submission.difficulty || 3) + " / 5";
      if (tags) tags.replaceChildren();
      if (tags) {
        (submission.knowledge_points || []).forEach(function (tag) {
          tags.appendChild(UI.createElement("span", "tag", tag));
        });
      }
      if (recognized) UI.renderMath(recognized, submission.recognized_text || "");
      if (errorWrap && errorText) {
        if (submission.error_type) {
          errorWrap.hidden = false;
          UI.renderMath(errorText, submission.error_type);
        } else {
          errorWrap.hidden = true;
        }
      }
      if (answer) UI.renderMath(answer, submission.final_answer || "");
      if (solution) UI.renderMath(solution, submission.solution || "");
      renderVariants(submission.variants || []);
      if (commentWrap && comment) {
        if (submission.teacher_comment) {
          commentWrap.hidden = false;
          UI.renderMath(comment, submission.teacher_comment);
        } else {
          commentWrap.hidden = true;
        }
      }
      clearDetailTimer();
    } else {
      if (content) content.hidden = true;
      if (reviewing) reviewing.hidden = false;
      scheduleDetailPoll(submission.id);
    }
  }

  async function openDetail(id) {
    clearDetailTimer();
    currentDetailId = id;
    const dialog = get("detail-dialog");
    try {
      const data = await UI.api("/api/student/submissions/" + encodeURIComponent(id));
      if (currentDetailId !== id) return;
      const url = new URL(window.location.href);
      url.searchParams.set("submission", id);
      window.history.replaceState({}, "", url.pathname + url.search);
      renderDetail(data.submission);
      UI.openDialog(dialog);
    } catch (error) {
      currentDetailId = null;
      UI.showToast(error.message || "加载题目失败", "error");
    }
  }

  async function init() {
    const user = await UI.requireRole("student");
    if (!user) return;
    bindUpload();
    bindDialogs();
    bindStudentVideos();
    await loadSubmissions();
    await loadVideos();
    const url = new URL(window.location.href);
    const submissionId = url.searchParams.get("submission");
    if (submissionId) openDetail(submissionId);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
