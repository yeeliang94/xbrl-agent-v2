import { ROLES, type Role } from "./words";

/** The two roles, each with what it may do. Exactly one is on: it has the ink border, as a chosen answer does. */
export function RoleOptions({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  return (
    <div className="role-opts" role="radiogroup" aria-label="Role">
      {ROLES.map((role) => {
        const on = role.id === value;
        return (
          <button key={role.id} type="button" role="radio" aria-checked={on} aria-label={role.name} className={on ? "role-opt on" : "role-opt"} onClick={() => onChange(role.id)}>
            <span>{role.name}</span>
            <span>{role.may}</span>
          </button>
        );
      })}
    </div>
  );
}
