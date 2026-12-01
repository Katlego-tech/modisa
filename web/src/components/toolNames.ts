// What each agent tool is called in the panel: the finished line, and the step in progress.
// An unknown tool shows its own name, so a new server tool is never hidden.

export const TOOL_DONE: Record<string, string> = {
  get_ticket: "Read the ticket",
  get_machine_status: "Checked machine status",
  list_lab_machines: "Listed lab machines",
  list_my_tickets: "Listed your tickets",
  request_restart: "Proposed a restart",
  add_ticket_note: "Added a ticket note",
  confirm_with_technician: "Asked for your approval",
};

export const TOOL_DOING: Record<string, string> = {
  get_ticket: "Reading the ticket",
  get_machine_status: "Checking machine status",
  list_lab_machines: "Listing lab machines",
  list_my_tickets: "Listing your tickets",
  request_restart: "Proposing a restart",
  add_ticket_note: "Adding a ticket note",
  confirm_with_technician: "Asking for your approval",
};
