export type DeviceId = 'shoecare' | 'winecellar';
export type CommandStatus = 'queued' | 'executing' | 'confirmed' | 'failed' | 'uncertain';
export interface PublicError { code: string; message: string; details?: Record<string, unknown> }
export interface CommandResult {
  request_id: string;
  device_id: DeviceId | null;
  action?: string;
  status: CommandStatus;
  error?: PublicError | null;
  applied?: Record<string, unknown>;
  effects?: string[];
  created_at?: string;
}
export interface Compartment {
  course: string | null; phase_raw: string | null;
  remaining_minutes: number | null; initial_minutes: number | null;
  dry_minutes: number | null; stopped: boolean | null;
}
export interface Device {
  id: DeviceId; name: string; model: string | null;
  online: boolean | null; stale: boolean;
  observed_at: string | null; source_updated_at: string | null;
  revision: number; last_error: PublicError | null;
  pending_commands: string[];
  state: {
    power?: string; operation?: string; door?: string;
    dual_care?: boolean | null; upper?: Compartment; lower?: Compartment;
    reservation?: { enabled: boolean | null; reported_minutes: number | null };
    keeping?: { enabled: boolean | null; remaining_minutes: number | null };
    error?: { raw_code: string; message: string } | null;
    target_temperature_c?: number | null;
    room_condition?: { raw_code: string | null; label: string | null };
    light?: { brightness_percent: number | null; mode: string };
    display_locked?: boolean | null;
  };
  settings: {
    sound_level?: string | null; end_melody?: number | null; initial_screen?: number | null;
    auto_order_courses?: boolean | null; panel_courses?: string[] | null;
    touch_sound_enabled?: boolean | null; door_alarm_sound?: string | null;
    door_alarm_delay_seconds?: number | null; notifications_enabled?: boolean | null;
  };
}
export interface Connection { state?: string; last_error?: string | null; checked_at?: string | null }
export interface SharedUi { values: Record<string, unknown>; ui_revision: number; client_id?: string; mutation_id?: string }
export interface Snapshot {
  connection: Connection; devices: Device[];
  ui_state?: SharedUi; recent_commands?: CommandResult[];
  pending_commands: CommandResult[]; resource_versions: Record<string, number>;
}
export interface Capabilities {
  id: DeviceId;
  capabilities: { actions: Record<string, { verification?: string; verified_values?: number[] }> };
}
export interface Envelope<T> { data: T; meta: { server_id: string; revision: number } }
export interface Energy { items: { date: string; consumption: number | null; unit: string }[] }
export interface LightSchedule { id: string; start_time: string; end_time: string; brightness_percent: number; active: boolean }
export interface Schedules { mode: string; default_brightness_percent: number | null; timezone: string; items: LightSchedule[] }
export interface Wine {
  id: string; name: string; kind: string | null; position: string | null;
  saved_date: string; count: number; rating: number | null; notes: string | null;
  empty: boolean | null; opened: boolean | null;
}
export interface History { items: { timestamp: string; upper: Compartment; lower: Compartment; operation: string }[] }
export interface Firmware { update_available: boolean | null; parts: { part_number: string; version: string | null }[]; modem: { version: string | null } }
