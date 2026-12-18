const API = "http://localhost:5558";

/* ---------- SIGNUP ---------- */
async function signup() {
  const username = document
    .getElementById("signupUsername")
    .value
    .trim();
  const password = document
    .getElementById("signupPassword")
    .value
    .trim();

  if (!username) {
    alert("Username required");
    return;
  }

  if (!password) {
    alert("Password required");
    return;
  }

  const res = await fetch(
    `${API}/auth/signup?username=${encodeURIComponent(username)}&password=${encodeURIComponent(password)}`,
    { method: "POST" }
  );

  if (res.status === 409) {
    alert("Username already exists");
    return;
  }

  if (!res.ok) {
    alert("Signup failed");
    return;
  }

  const data = await res.json();

  localStorage.setItem("user_id", data.user_id);
  localStorage.setItem("username", data.username);
  console.log("Signed in as:", data.username);
  window.location.href = "login.html";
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

  const data = await res.json();

  localStorage.setItem("user_id", data.user_id);
  localStorage.setItem("username", data.username);
  console.log("Logged in as:", data.username);

  window.location.href = "home.html";
}
