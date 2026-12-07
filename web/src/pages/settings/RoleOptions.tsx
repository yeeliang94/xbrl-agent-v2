import { Segmented } from "../../components/Segmented";
import { ROLES, type Role } from "./words";

const OPTIONS = ROLES.map((role) => ({ value: role.id, label: role.name }));

/** The two roles as the shared choice row, as every one-of-a-few choice in the app (docs/design.md: one
 * component per job, no helper text under fields). */
export function RoleChoice({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  return <Segmented label="Role" options={OPTIONS} value={value} onChange={onChange} />;
}

/** The role in a form: its label above the choice row, as the fields beside it. */
export function RoleOptions({ value, onChange }: { value: Role; onChange: (role: Role) => void }) {
  return (
    <div className="field">
      <span>Role</span>
      <RoleChoice value={value} onChange={onChange} />
    </div>
  );
}
