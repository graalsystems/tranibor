package systems.graal.tranibor.ui

/** What the phone does with an agent, and in which project: a voice or prompt session always runs in one. */
sealed interface AgentUse {
    data class Talk(val project: String) : AgentUse
    data class Chat(val project: String) : AgentUse

    /** An organisation-wide agent and no project chosen yet: the person picks one, then talks or chats. */
    data object PickProject : AgentUse
    data object Hosted : AgentUse
    data object None : AgentUse
}

/**
 * [kind] is the runtime kind of the agent's version, [agentProject] the project the agent belongs to (none for an
 * organisation-wide agent), [chosen] the project the person picked on the phone. The agent's own project wins.
 */
fun agentUse(kind: String, agentProject: String?, chosen: String?): AgentUse {
    val project = agentProject ?: chosen
    return when (kind) {
        "voice" -> project?.let { AgentUse.Talk(it) } ?: AgentUse.PickProject
        "prompt" -> project?.let { AgentUse.Chat(it) } ?: AgentUse.PickProject
        "hosted" -> AgentUse.Hosted
        else -> AgentUse.None
    }
}
