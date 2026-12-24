const API = "";

const form = document.getElementById("authForm");
const mode = form.dataset.mode; // "login" | "signup"
const usernameEl = document.getElementById("username");
const passwordEl = document.getElementById("password");
const submitBtn = document.getElementById("submitBtn");
const formError = document.getElementById("formError");
const submitLabel = submitBtn.textContent;

const EYE = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.9 10.9 0 0 1 12 20c-7 0-11-8-11-8a18.5 18.5 0 0 1 5.06-5.94M9.9 4.24A9.1 9.1 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19M1 1l22 22"/></svg>';

/* ---------- show / hide password ---------- */
const toggle = document.getElementById("togglePw");
toggle.innerHTML = EYE;
toggle.addEventListener("click", () => {
  const show = passwordEl.type === "password";
  passwordEl.type = show ? "text" : "password";
  toggle.innerHTML = show ? EYE_OFF : EYE;
  toggle.setAttribute("aria-pressed", String(show));
  toggle.setAttribute("aria-label", show ? "Hide password" : "Show password");
});

/* ---------- password strength (signup only, advisory) ---------- */
const strength = document.getElementById("strength");
if (strength) {
  const text = document.getElementById("strengthText");
  const labels = ["", "Weak", "Fair", "Good", "Strong"];
  passwordEl.addEventListener("input", () => {
    const p = passwordEl.value;
    let score = 0;
    if (p.length >= 8) score++;
    if (p.length >= 12) score++;
    if (/[a-z]/.test(p) && /[A-Z]/.test(p)) score++;
    if (/\d/.test(p) && /[^A-Za-z0-9]/.test(p)) score++;
    if (!p) score = 0;
    else score = Math.max(score, 1);
    strength.dataset.level = String(score);
    text.textContent = p
      ? `Password strength: ${labels[score]}`
      : "Use 8+ characters with a mix of letters, numbers and symbols.";
  });
}

/* ---------- inline errors ---------- */
function setFieldError(field, message) {
  const wrap = document.getElementById(`${field}Field`);
  const err = document.getElementById(`${field}Error`);
  wrap.classList.toggle("invalid", !!message);
  err.textContent = message || "";
  document.getElementById(field).setAttribute("aria-invalid", message ? "true" : "false");
}

function setFormError(message) {
  formError.hidden = !message;
  formError.textContent = message || "";
}

function setLoading(on) {
  submitBtn.disabled = on;
  submitBtn.innerHTML = on
    ? `<span class="spinner"></span> ${mode === "login" ? "Logging in…" : "Creating account…"}`
    : submitLabel;
}

[usernameEl, passwordEl].forEach(el =>
  el.addEventListener("input", () => {
    setFieldError(el.id, "");
    setFormError("");
  }));

/* ---------- submit ---------- */
let redirecting = false;
form.addEventListener("submit", async e => {
  e.preventDefault();
  setFormError("");

  const username = usernameEl.value.trim();
  const password = passwordEl.value; // not trimmed: spaces may be intentional

  setFieldError("username", username ? "" : "Please enter a username.");
  setFieldError("password", password ? "" : "Please enter a password.");
  if (!username) return usernameEl.focus();
  if (!password) return passwordEl.focus();

  setLoading(true);
  try {
    const res = await fetch(`${API}/auth/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });

    if (res.status === 409) {
      setFieldError("username", "That username is taken. Try another one.");
      usernameEl.focus();
      return;
    }
    if (res.status === 401) {
      setFormError("Incorrect username or password.");
      passwordEl.select();
      return;
    }
    if (!res.ok) {
      setFormError(mode === "login"
        ? "Couldn't log you in. Please try again."
        : "Couldn't create your account. Please try again.");
      return;
    }

    const data = await res.json();
    localStorage.setItem("token", data.access_token);
    localStorage.setItem("user_id", data.user_id);
    localStorage.setItem("username", data.username);
    redirecting = true;
    window.location.href = "/";
  } catch {
    setFormError("Can't reach the server. Check your connection and try again.");
  } finally {
    if (!redirecting) setLoading(false); // stay disabled while redirecting
  }
});
