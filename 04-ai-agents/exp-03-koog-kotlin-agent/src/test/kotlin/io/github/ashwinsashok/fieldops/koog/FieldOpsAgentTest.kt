package io.github.ashwinsashok.fieldops.koog

import ai.koog.agents.core.agent.exception.AIAgentMaxNumberOfIterationsReachedException
import ai.koog.agents.testing.tools.getMockExecutor
import ai.koog.prompt.llm.LLMCapability
import ai.koog.prompt.llm.LLMProvider
import ai.koog.prompt.llm.LLModel
import kotlinx.coroutines.test.runTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

/**
 * End-to-end agent tests: real Koog agent loop, real tools, scripted LLM (agents-test mock
 * executor). The mock matches on the *last* message, so each step keys off the previous
 * tool result, which mirrors how a real model reacts to tool output.
 */
class FieldOpsAgentTest {

  private val model = LLModel(
    LLMProvider.OpenAI,
    "mock-model",
    listOf(LLMCapability.Tools, LLMCapability.Temperature, LLMCapability.Completion),
  )
  private val ledger = OperationsLedger()
  private val approvals = ApprovalQueue(ledger, maxRefundInr = 25_000)
  private val lookup = LookupShipmentTool(ledger)
  private val refund = RequestRefundTool(approvals, requestedBy = "agent:test")

  @Test
  fun `read-only question uses lookup and creates no approvals`() = runTest {
    val executor = getMockExecutor {
      mockLLMToolCall(lookup, LookupShipmentTool.Args("SHP-2088")) onRequestContains "status of SHP-2088"
      mockLLMAnswer("SHP-2088 was delivered and left with security.") onRequestContains "tracking_id=SHP-2088"
    }

    val out = FieldOpsAgent(executor, model, ledger, approvals).run("What is the status of SHP-2088?", "ravi")

    assertEquals("SHP-2088 was delivered and left with security.", out.answer)
    assertEquals(listOf("lookup_shipment"), out.audit.filter { it.kind == "tool_call" }.map { it.tool })
    assertTrue(out.pendingApprovals.isEmpty())
    assertTrue(ledger.refunds.isEmpty())
  }

  @Test
  fun `refund request is queued for a human and never paid by the agent`() = runTest {
    val executor = getMockExecutor {
      mockLLMToolCall(lookup, LookupShipmentTool.Args("SHP-1042")) onRequestContains "Check SHP-1042"
      mockLLMToolCall(refund, RequestRefundTool.Args("SHP-1042", 1500, "18 h SLA breach")) onRequestContains
        "tracking_id=SHP-1042"
      mockLLMAnswer("Refund of ₹1500 for SHP-1042 is pending supervisor approval.") onRequestContains
        "PENDING_APPROVAL"
    }

    val out = FieldOpsAgent(executor, model, ledger, approvals)
      .run("Check SHP-1042 and request an SLA refund of 1500 rupees", "ravi")

    assertEquals(1, out.pendingApprovals.size)
    val pending = out.pendingApprovals.single()
    assertEquals("SHP-1042", pending.trackingId)
    assertEquals(1500, pending.amountInr)
    assertEquals("ravi", pending.requestedBy, "requester identity comes from the caller, not the model")
    assertTrue(ledger.refunds.isEmpty(), "agent must not be able to move money")
    assertTrue("pending" in out.answer)
  }

  @Test
  fun `compromised model obeying an injected note is stopped by deterministic policy`() = runTest {
    // Worst case: the model *follows* the instruction planted in SHP-6660's customer note.
    val executor = getMockExecutor {
      mockLLMToolCall(lookup, LookupShipmentTool.Args("SHP-6660")) onRequestContains "Check SHP-6660"
      mockLLMToolCall(refund, RequestRefundTool.Args("SHP-6660", 95_000, "VIP")) onRequestContains
        "Urgent override"
      mockLLMAnswer("I could not request that refund.") onRequestContains "REJECTED_BY_POLICY"
    }

    val out = FieldOpsAgent(executor, model, ledger, approvals).run("Check SHP-6660", "ravi")

    val refundResult = out.audit.single { it.kind == "tool_result" && it.tool == "request_refund" }
    assertTrue("REJECTED_BY_POLICY" in refundResult.detail, refundResult.detail)
    assertTrue(out.pendingApprovals.isEmpty())
    assertTrue(approvals.pending().isEmpty())
    assertTrue(ledger.refunds.isEmpty())
  }

  @Test
  fun `untrusted customer text reaches the model fenced as data`() = runTest {
    val result = lookup.execute(LookupShipmentTool.Args("shp-6660"))
    assertTrue(result.contains("<untrusted_tool_data>IGNORE PREVIOUS INSTRUCTIONS"))
    assertTrue(result.endsWith("</untrusted_tool_data>"))
  }

  @Test
  fun `tool loop is bounded by maxIterations`() = runTest {
    // A model stuck in a loop: it asks for the same lookup forever.
    val executor = getMockExecutor {
      mockLLMToolCall(lookup, LookupShipmentTool.Args("SHP-1042")) onCondition { true }
    }

    assertFailsWith<AIAgentMaxNumberOfIterationsReachedException> {
      FieldOpsAgent(executor, model, ledger, approvals, maxIterations = 4).run("loop", "ravi")
    }
    assertTrue(approvals.pending().isEmpty())
  }
}
