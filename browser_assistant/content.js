async function loadProfile() {
  try {
    const url = chrome.runtime.getURL("data/profile.json");
    const response = await fetch(url);
    if (!response.ok) {
      return null;
    }
    return await response.json();
  } catch {
    return null;
  }
}

function normalize(text) {
  return (text || "").trim().toLowerCase();
}

function normalizeCompany(text) {
  return normalize(text)
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\b(inc|llc|ltd|corp|corporation|technologies|technology|solutions|systems)\b/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function buildOverlay() {
  let overlay = document.getElementById("jobhunt-assistant-overlay");
  if (overlay) {
    return overlay;
  }

  overlay = document.createElement("aside");
  overlay.id = "jobhunt-assistant-overlay";
  overlay.innerHTML = `
    <div class="jobhunt-card">
      <h2>JobHunt Assistant</h2>
      <p class="jobhunt-subtitle">Saved answers for the current application</p>
      <div id="jobhunt-company-warning" class="jobhunt-warning hidden"></div>
      <div id="jobhunt-job-fit" class="jobhunt-fit hidden"></div>
      <button id="jobhunt-fill-fields" class="jobhunt-action" type="button">Fill visible fields</button>
      <p id="jobhunt-fill-status" class="jobhunt-status hidden"></p>
      <ul id="jobhunt-answer-list" class="jobhunt-answer-list"></ul>
      <p id="jobhunt-empty" class="jobhunt-empty">No matching questions detected yet.</p>
      <p class="jobhunt-footnote">Review before you submit. This helper does not submit applications.</p>
    </div>
  `;
  document.body.appendChild(overlay);
  return overlay;
}

function getVisibleQuestionText() {
  const selectors = [
    "label",
    ".jobs-easy-apply-form-section__grouping label",
    ".artdeco-text-input--label",
    "legend"
  ];

  const result = [];
  for (const selector of selectors) {
    const nodes = document.querySelectorAll(selector);
    nodes.forEach((node) => {
      const text = normalize(node.textContent);
      if (text) {
        result.push(text);
      }
    });
  }
  return Array.from(new Set(result));
}

function detectCompanyName() {
  const selectors = [
    ".jobs-unified-top-card__company-name a",
    ".job-details-jobs-unified-top-card__company-name a",
    ".jobs-company__name"
  ];

  for (const selector of selectors) {
    const node = document.querySelector(selector);
    if (node && normalize(node.textContent)) {
      return node.textContent.trim();
    }
  }
  return "";
}

function detectJobTitle() {
  const selectors = [
    ".jobs-unified-top-card__job-title",
    ".job-details-jobs-unified-top-card__job-title",
    "h1"
  ];

  for (const selector of selectors) {
    const node = document.querySelector(selector);
    if (node && normalize(node.textContent)) {
      return node.textContent.trim();
    }
  }
  return "";
}

function findShortlistedJob(profile, company, title) {
  const normalizedCompany = normalizeCompany(company);
  const normalizedTitle = normalize(title);
  return (profile?.shortlisted_jobs || []).find((job) => {
    return normalizeCompany(job.company) === normalizedCompany && normalize(job.title) === normalizedTitle;
  });
}

function buildAnswerMap(profile) {
  const candidate = profile?.candidate || {};
  return {
    ...(profile?.answers || {}),
    name: candidate.name || "",
    "full name": candidate.name || "",
    email: candidate.email || "",
    phone: candidate.phone || "",
    "phone number": candidate.phone || "",
    location: candidate.location || ""
  };
}

function findAnswer(question, answers) {
  const normalizedQuestion = normalize(question);
  if (answers[normalizedQuestion] && normalize(answers[normalizedQuestion])) {
    return answers[normalizedQuestion];
  }

  return Object.entries(answers).find(([key, value]) => {
    const normalizedKey = normalize(key);
    return normalizedKey && normalizedQuestion.includes(normalizedKey) && normalize(value);
  })?.[1];
}

function findControlForLabel(label) {
  if (label.htmlFor) {
    const linked = document.getElementById(label.htmlFor);
    if (linked) {
      return linked;
    }
  }

  const nested = label.querySelector("input, textarea, select");
  if (nested) {
    return nested;
  }

  const grouping = label.closest(
    ".jobs-easy-apply-form-section__grouping, .fb-dash-form-element, fieldset, div"
  );
  return grouping?.querySelector("input, textarea, select") || null;
}

function setNativeValue(control, value) {
  if (control instanceof HTMLSelectElement) {
    const option = Array.from(control.options).find((item) => {
      return normalize(item.textContent) === normalize(value) || normalize(item.value) === normalize(value);
    });
    if (!option) {
      return false;
    }
    control.value = option.value;
  } else if (control instanceof HTMLInputElement && control.type === "radio") {
    const group = Array.from(document.querySelectorAll(`input[type="radio"][name="${CSS.escape(control.name)}"]`));
    const desired = normalize(value);
    const match = group.find((item) => {
      const label = item.id ? document.querySelector(`label[for="${CSS.escape(item.id)}"]`) : null;
      return normalize(item.value) === desired || normalize(label?.textContent) === desired;
    });
    if (!match) {
      return false;
    }
    match.click();
    return true;
  } else if (control instanceof HTMLInputElement && control.type === "checkbox") {
    const desired = ["yes", "true", "1"].includes(normalize(value));
    if (control.checked !== desired) {
      control.click();
    }
    return true;
  } else {
    const prototype = control instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
    if (setter) {
      setter.call(control, String(value));
    } else {
      control.value = String(value);
    }
  }

  control.dispatchEvent(new Event("input", { bubbles: true }));
  control.dispatchEvent(new Event("change", { bubbles: true }));
  return true;
}

function fillVisibleFields(profile) {
  const company = detectCompanyName();
  const restricted = (profile?.restricted_companies || []).some((name) => {
    return normalizeCompany(name) === normalizeCompany(company);
  });
  if (restricted) {
    return { filled: 0, missing: 0, message: `Blocked for restricted company: ${company}` };
  }

  const answers = buildAnswerMap(profile);
  const labels = Array.from(document.querySelectorAll("label, legend, .artdeco-text-input--label"));
  const handledControls = new Set();
  let filled = 0;
  let missing = 0;

  labels.forEach((label) => {
    const question = label.textContent?.trim();
    const control = findControlForLabel(label);
    if (!question || !control || handledControls.has(control)) {
      return;
    }
    if (control instanceof HTMLInputElement && ["file", "hidden", "submit", "button"].includes(control.type)) {
      return;
    }

    handledControls.add(control);
    const answer = findAnswer(question, answers);
    if (answer === undefined || answer === null || !String(answer).trim()) {
      missing += 1;
      return;
    }
    if (setNativeValue(control, answer)) {
      filled += 1;
    } else {
      missing += 1;
    }
  });

  return {
    filled,
    missing,
    message: `Filled ${filled} field${filled === 1 ? "" : "s"}; ${missing} still need review.`
  };
}

function renderOverlay(profile) {
  const overlay = buildOverlay();
  const answerList = overlay.querySelector("#jobhunt-answer-list");
  const emptyState = overlay.querySelector("#jobhunt-empty");
  const warning = overlay.querySelector("#jobhunt-company-warning");
  const fitBox = overlay.querySelector("#jobhunt-job-fit");

  const visibleQuestions = getVisibleQuestionText();
  const answers = buildAnswerMap(profile);
  const matches = [];

  visibleQuestions.forEach((question) => {
    const answer = findAnswer(question, answers);

    if (answer) {
      matches.push({ question, answer });
    }
  });

  answerList.innerHTML = "";
  matches.forEach(({ question, answer }) => {
    const item = document.createElement("li");
    item.className = "jobhunt-answer-item";
    item.innerHTML = `<strong>${question}</strong><span>${answer}</span>`;
    answerList.appendChild(item);
  });

  emptyState.style.display = matches.length ? "none" : "block";

  const company = detectCompanyName();
  const title = detectJobTitle();
  const restricted = (profile?.restricted_companies || []).some((name) => {
    return normalizeCompany(name) === normalizeCompany(company);
  });
  if (restricted) {
    warning.textContent = `Restricted company detected: ${company}`;
    warning.classList.remove("hidden");
  } else {
    warning.classList.add("hidden");
    warning.textContent = "";
  }

  const shortlistedJob = findShortlistedJob(profile, company, title);
  if (shortlistedJob) {
    const fit = shortlistedJob.fit_details || {};
    const salary = fit.salary_floor ? `Salary floor: ${fit.salary_floor}` : "Salary floor not detected";
    const experience = fit.experience_years ? `Experience: ${fit.experience_years}+ years` : "Experience not detected";
    const preferred = (fit.matched_preferred_keywords || []).join(", ");
    fitBox.innerHTML = `
      <strong>Reviewed match: ${shortlistedJob.score}</strong>
      <span>${salary}</span>
      <span>${experience}</span>
      <span>${preferred ? `Preferred keywords: ${preferred}` : shortlistedJob.summary}</span>
    `;
    fitBox.classList.remove("hidden");
  } else {
    fitBox.classList.add("hidden");
    fitBox.textContent = "";
  }
}

async function start() {
  const profile = await loadProfile();
  const overlay = buildOverlay();
  const fillButton = overlay.querySelector("#jobhunt-fill-fields");
  const fillStatus = overlay.querySelector("#jobhunt-fill-status");
  fillButton.addEventListener("click", () => {
    const result = fillVisibleFields(profile);
    fillStatus.textContent = result.message;
    fillStatus.classList.remove("hidden");
  });
  renderOverlay(profile);

  const observer = new MutationObserver(() => {
    renderOverlay(profile);
  });

  observer.observe(document.body, {
    childList: true,
    subtree: true
  });
}

start();
