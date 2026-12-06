package com.jarvis.local.companion.ui

/** One-tap panel actions for the Remote PC group (routes and grants: see RemotePcCall in QuickPc.kt). */
object RemotePcActions {
    val all: List<QuickActionSpec> = listOf(PcStatusAction, PrivacyAction(true), PrivacyAction(false), LockPcAction)
}
