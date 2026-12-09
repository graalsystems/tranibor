package systems.graal.tranibor.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class AgentUseTest {
    @Test fun `an organisation-wide voice agent asks for a project, then talks in the one picked`() {
        assertEquals(AgentUse.PickProject, agentUse("voice", null, null))
        assertEquals(AgentUse.Talk("support"), agentUse("voice", null, "support"))
    }

    @Test fun `an organisation-wide prompt agent chats in the project picked`() {
        assertEquals(AgentUse.PickProject, agentUse("prompt", null, null))
        assertEquals(AgentUse.Chat("support"), agentUse("prompt", null, "support"))
    }

    @Test fun `an agent of a project is used there, whatever was picked elsewhere`() {
        assertEquals(AgentUse.Talk("desk"), agentUse("voice", "desk", "support"))
        assertEquals(AgentUse.Chat("desk"), agentUse("prompt", "desk", null))
    }

    @Test fun `a hosted agent and an unknown runtime offer no session`() {
        assertEquals(AgentUse.Hosted, agentUse("hosted", null, "support"))
        assertEquals(AgentUse.None, agentUse("workflow", "desk", null))
    }
}
