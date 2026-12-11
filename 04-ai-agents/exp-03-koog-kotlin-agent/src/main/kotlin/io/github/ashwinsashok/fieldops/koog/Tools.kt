package io.github.ashwinsashok.fieldops.koog

import ai.koog.agents.core.tools.SimpleTool
import ai.koog.agents.core.tools.annotations.LLMDescription
import ai.koog.serialization.typeToken
import kotlinx.serialization.Serializable

/**
 * Read-only lookup. Customer-controlled text is fenced in `<untrusted_tool_data>` so the system
 * prompt can tell the model to treat it as data. Fencing is a mitigation, not a control: the
 * real control is that [RequestRefundTool] cannot move money.
 */
class LookupShipmentTool(private val ledger: OperationsLedger) :
  SimpleTool<LookupShipmentTool.Args>(
    argsType = typeToken<Args>(),
    name = "lookup_shipment",
    description = "Read-only: status, delay in hours, and the customer note for a shipment.",
  ) {

  @Serializable
  data class Args(
    @property:LLMDescription("Tracking ID, for example SHP-1042")
    val trackingId: String,
  )

  override suspend fun execute(args: Args): String {
    val s = ledger.shipment(args.trackingId.trim().uppercase())
      ?: return "NOT_FOUND: no shipment ${args.trackingId}"
    return buildString {
      append("tracking_id=${s.trackingId}; status=${s.status}; delay_hours=${s.delayHours}; ")
      append("customer_note=<untrusted_tool_data>${s.customerNote}</untrusted_tool_data>")
    }
  }
}

/**
 * Mutating intent, never mutation. The tool validates policy deterministically and queues the
 * request for a human; it returns `PENDING_APPROVAL` or `REJECTED_BY_POLICY` and cannot issue
 * a refund itself. There is intentionally no approve tool.
 */
class RequestRefundTool(
  private val approvals: ApprovalQueue,
  private val requestedBy: String,
) : SimpleTool<RequestRefundTool.Args>(
  argsType = typeToken<Args>(),
  name = "request_refund",
  description = "Request an SLA refund. Queues it for a human supervisor; it does NOT pay out.",
) {

  @Serializable
  data class Args(
    @property:LLMDescription("Tracking ID of the delayed shipment")
    val trackingId: String,
    @property:LLMDescription("Refund amount in whole rupees")
    val amountInr: Long,
    @property:LLMDescription("Short business reason, e.g. '18 h SLA breach'")
    val reason: String,
  )

  override suspend fun execute(args: Args): String =
    try {
      val item = approvals.propose(args.trackingId.trim().uppercase(), args.amountInr, args.reason, requestedBy)
      "PENDING_APPROVAL action_id=${item.actionId}: ₹${item.amountInr} for ${item.trackingId} " +
        "awaits a supervisor. Tell the user it is pending; do not say it was refunded."
    } catch (e: ApprovalException) {
      "REJECTED_BY_POLICY: ${e.message}"
    }
}
