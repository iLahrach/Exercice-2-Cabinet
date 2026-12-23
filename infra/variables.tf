variable "project" {
  description = "Identifiant du projet Google Cloud."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{4,28}[a-z0-9]$", var.project))
    error_message = "Identifiant GCP attendu (6 à 30 caractères)."
  }
}

variable "region" {
  description = "Région commune des services."
  type        = string
  validation {
    condition     = can(regex("^[a-z]+-[a-z]+[0-9]+$", var.region))
    error_message = "Région attendue, par exemple europe-west1."
  }
}

variable "image" {
  description = "Image déjà publiée, identifiée par son empreinte immuable."
  type        = string
  validation {
    condition     = can(regex("^.+@sha256:[0-9a-f]{64}$", var.image))
    error_message = "Indiquer une image avec son digest SHA-256."
  }
}

variable "graph_version" {
  description = "Version de Graph API activée pour l’application Meta."
  type        = string
  validation {
    condition     = can(regex("^v[0-9]+[.][0-9]+$", var.graph_version))
    error_message = "Format attendu vN.N."
  }
}

# Activation explicite après préparation des identifiants SQL et du schéma.
variable "runtime" {
  type = object({
    doctors               = set(string)
    notification_channels = set(string)
    relay_account         = string
    secret_versions       = map(string)
  })
  default = null
  validation {
    condition = var.runtime == null ? true : (
      length(var.runtime.doctors) > 0 && length(var.runtime.notification_channels) > 0 &&
      alltrue([for d in var.runtime.doctors : can(regex("^user:[^ @]+@[^ @]+$", d))]) &&
      can(regex("^[^ @]+@[^ @]+[.]gserviceaccount[.]com$", var.runtime.relay_account)) &&
      alltrue([for name in local.secret_names : can(regex("^[1-9][0-9]*$", var.runtime.secret_versions[name]))])
    )
    error_message = "Pour le runtime, les médecins nominatifs, le relais, les canaux et les versions des secrets sont requis."
  }
}
