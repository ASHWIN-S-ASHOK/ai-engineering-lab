package io.github.ashwinsashok.fieldops.koog

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The human half of the loop: plain Kotlin, no LLM involved. */
class ApprovalQueueTest {

  private val ledger = OperationsLedger()
  private val queue = ApprovalQueue(ledger, maxRefundInr = 25_000)

  @Test
  fun `approval by a different person issues exactly one refund`() {
    val item = queue.propose("SHP-1042", 1500, "18 h SLA breach", requestedBy = "agent:ravi")

    val refund = queue.approve(item.actionId, reviewer = "meera")

    assertEquals("REF-0001", refund.refundId)
    assertEquals("meera", refund.approvedBy)
    assertEquals(listOf(refund), ledger.refunds)
    assertEquals(ApprovalStatus.APPROVED, queue.get(item.actionId)?.status)
  }

  @Test
  fun `requester cannot approve their own action`() {
    val item = queue.propose("SHP-1042", 1500, "SLA", requestedBy = "meera")
    val e = assertFailsWith<ApprovalException> { queue.approve(item.actionId, reviewer = "meera") }
    assertTrue("Separation of duties" in e.message!!)
    assertTrue(ledger.refunds.isEmpty())
  }

  @Test
  fun `an action can be decided only once`() {
    val item = queue.propose("SHP-1042", 1500, "SLA", requestedBy = "agent")
    queue.reject(item.actionId, reviewer = "meera")
    assertFailsWith<ApprovalException> { queue.approve(item.actionId, reviewer = "joseph") }
    assertTrue(ledger.refunds.isEmpty())
  }

  @Test
  fun `unknown action ids are refused`() {
    assertFailsWith<ApprovalException> { queue.approve("act-nope", reviewer = "meera") }
  }

  @Test
  fun `policy rejects over-cap, short delays and unknown shipments before queueing`() {
    assertTrue(queue.policyViolation("SHP-1042", 95_000)!!.contains("policy cap"))
    assertTrue(queue.policyViolation("SHP-6660", 500)!!.contains("12 h"))
    assertTrue(queue.policyViolation("SHP-9999", 500)!!.contains("Unknown"))
    assertTrue(queue.policyViolation("SHP-1042", 0)!!.contains("positive"))
    assertNull(queue.policyViolation("SHP-1042", 1500))
    assertFailsWith<ApprovalException> { queue.propose("SHP-1042", 95_000, "x", "agent") }
    assertTrue(queue.pending().isEmpty())
  }
}
