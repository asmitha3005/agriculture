(() => {
  const postJSON = async (url, body = {}) => {
    const response = await fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      credentials: "same-origin",
      body: JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed.");
    return data;
  };
  const show = (element, message, bad = false) => {
    if (!element) return;
    element.textContent = message;
    element.style.color = bad ? "#ff9b9b" : "#8fe8a9";
  };

  const loginButton = document.querySelector("[data-passkey-login]");
  if (loginButton) {
    loginButton.addEventListener("click", async () => {
      const email = document.querySelector("#login-email")?.value?.trim();
      const status = document.querySelector("#passkey-status");
      if (!email) return show(status, "Enter your email address first.", true);
      if (!window.PublicKeyCredential || !PublicKeyCredential.parseRequestOptionsFromJSON) {
        return show(status, "Passkeys are not supported by this browser. Please use password login.", true);
      }
      loginButton.disabled = true;
      try {
        show(status, "Waiting for your device authentication…");
        const options = await postJSON("/passkeys/login/options", {email});
        const credential = await navigator.credentials.get({
          publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options)
        });
        const result = await postJSON("/passkeys/login/verify", credential.toJSON());
        window.location.assign(result.redirect);
      } catch (error) {
        show(status, error.message || "Passkey login was cancelled or failed.", true);
      } finally {
        loginButton.disabled = false;
      }
    });
  }

  document.querySelectorAll("[data-passkey-register]").forEach((button) => {
    button.addEventListener("click", async () => {
      const status = document.querySelector("#passkey-register-status");
      if (!window.PublicKeyCredential || !PublicKeyCredential.parseCreationOptionsFromJSON) {
        return show(status, "Passkeys are not supported by this browser. Try an updated Chrome browser.", true);
      }
      button.disabled = true;
      try {
        show(status, "Follow your phone's fingerprint or screen-lock prompt…");
        const options = await postJSON("/passkeys/register/options");
        const credential = await navigator.credentials.create({
          publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options)
        });
        const result = await postJSON("/passkeys/register/verify", credential.toJSON());
        show(status, result.message);
      } catch (error) {
        show(status, error.message || "Passkey registration was cancelled or failed.", true);
      } finally {
        button.disabled = false;
      }
    });
  });
})();