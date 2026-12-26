export interface Scan {
  id: string
  sketch_id: string | null
  /** Empty in the scans of older versions, whose status is COMPLETED even if they failed */
  name: string | null
  status: string | null
  error: string | null
  started_at: string | null
  completed_at: string | null
}
