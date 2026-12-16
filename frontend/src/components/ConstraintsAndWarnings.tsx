import type { ValidationIssueDto } from "../api/types";

interface ConstraintsAndWarningsProps {
  constraints: string[];
  warnings: ValidationIssueDto[];
}

export function ConstraintsAndWarnings({ constraints, warnings }: ConstraintsAndWarningsProps) {
  return (
    <section className="info-columns" aria-label="Dikkate alınan kısıtlar ve veri uyarıları">
      <div className="info-card">
        <h3>Dikkate Alınan Kısıtlar</h3>
        <ul>
          {constraints.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </div>

      <div className="info-card">
        <h3>Veri Kalitesi ve Varsayım Uyarıları ({warnings.length})</h3>
        {warnings.length === 0 ? (
          <p className="muted">Uyarı bulunmadı.</p>
        ) : (
          <ul>
            {warnings.map((w, idx) => (
              <li key={`${w.file_name}-${w.code}-${idx}`}>
                <strong>{w.file_name}</strong> [{w.code}]: {w.message}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
