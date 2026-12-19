variable "daily_turns_per_caller" {
  type        = number
  default     = 200
  nullable    = false
  description = "Daily limit of model turns for one caller (the signed-in user, or all anonymous callers together when Entra sign-in is off). The Lab counts a turn in memory and resets at 00:00 UTC. 0 means unlimited. Each replica counts on its own, so the real cap is replicas times this number."
  validation {
    condition     = var.daily_turns_per_caller == floor(var.daily_turns_per_caller) && var.daily_turns_per_caller >= 0 && var.daily_turns_per_caller <= 1000000
    error_message = "Set daily_turns_per_caller to a whole number from 0 to 1000000. 0 means unlimited."
  }
}

variable "daily_turns_per_lab" {
  type        = number
  default     = 1000
  nullable    = false
  description = "Daily limit of model turns for the whole Lab, for all callers together. The Lab counts a turn in memory and resets at 00:00 UTC. 0 means unlimited. Each replica counts on its own, so the real cap is replicas times this number."
  validation {
    condition     = var.daily_turns_per_lab == floor(var.daily_turns_per_lab) && var.daily_turns_per_lab >= 0 && var.daily_turns_per_lab <= 1000000
    error_message = "Set daily_turns_per_lab to a whole number from 0 to 1000000. 0 means unlimited."
  }
}

variable "lab_paused" {
  type        = bool
  default     = false
  nullable    = false
  description = "Set to true to pause the Lab. A paused Lab refuses new model turns and voice sessions with 'The Lab is paused by its owner.' It still serves its pages, configuration, and saved chats. Changing it makes a new Container App revision. It does not rebuild the image."
}

locals {
  usage_limit_env = {
    WORKBENCH_DAILY_TURNS_PER_CALLER = tostring(var.daily_turns_per_caller)
    WORKBENCH_DAILY_TURNS_PER_LAB    = tostring(var.daily_turns_per_lab)
    WORKBENCH_PAUSED                 = tostring(var.lab_paused)
  }
}
