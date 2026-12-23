import { type FormEvent, useState } from "react";
import { loginUser, type LoginResponseDto } from "../../api/pilotClient";

export interface PilotLoginFormProps {
  onLoginSuccess: (response: LoginResponseDto) => void;
  baseUrl?: string;
}

export function PilotLoginForm({ onLoginSuccess, baseUrl = "" }: PilotLoginFormProps) {
  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) {
      setErrorMsg("E-posta ve parola alanları zorunludur.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const response = await loginUser(email.trim(), password, baseUrl);
      setPassword("");
      onLoginSuccess(response);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Oturum açılamadı. Bilgilerinizi kontrol edin.",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="pilot-login-card" aria-label="Pilot Oturum Açma">
      <div className="pilot-banner">
        <strong>PİLOT ÇALIŞMA ALANI</strong> — Sunucu kontrollü güvenli oturum (
        <code>HttpOnly</code> çerez + CSRF korumalı). Demo verisiyle karıştırılmaz.
      </div>
      <h2>Pilot Hesabı ile Giriş Yap</h2>
      <form className="pilot-form" onSubmit={(e) => void handleSubmit(e)}>
        <div className="pilot-field">
          <label htmlFor="pilot-email">E-posta</label>
          <input
            id="pilot-email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            disabled={submitting}
            required
          />
        </div>
        <div className="pilot-field">
          <label htmlFor="pilot-password">Parola</label>
          <input
            id="pilot-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={submitting}
            required
          />
        </div>
        {errorMsg && (
          <div role="alert" className="import-error-alert">
            {errorMsg}
          </div>
        )}
        <button type="submit" className="btn-primary" disabled={submitting}>
          {submitting ? "Giriş yapılıyor..." : "Giriş Yap"}
        </button>
      </form>
    </section>
  );
}
