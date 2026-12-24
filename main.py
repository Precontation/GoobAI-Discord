import base64
from openai import AsyncClient
from openai.types.chat import ChatCompletionMessageParam
import discord
import dotenv
import os
import json
import requests
import asyncio
import re

dotenv.load_dotenv()

# Discord stuff
intents = discord.Intents.default()
intents.message_content = True

discord_client = discord.Client(
    intents=intents,
    allowed_mentions=discord.AllowedMentions(
        users=True, roles=False, everyone=False, replied_user=True
    ),
)
tree = discord.app_commands.CommandTree(discord_client)

admin_user_ids: set[int] = set(
    json.loads(os.getenv("ADMIN_USER_IDS", "[]"))
)  # probaby shouldnt hardcode peoples user ids without asking them so yeah

# AI stuff
ai_client = AsyncClient(
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    api_key=os.environ["GOOGLE_API_KEY"],
)

system_prompt_url = (
    "https://raw.githubusercontent.com/GoobApp/goobAI-system-prompt/main/prompt.txt"
)
system_prompt = ""

# Custom system prompt
custom_system_prompt = ""
remove_original_system_prompt = False

# Consts
ERROR_MESSAGE = "An error occurred :goob:"
ASSISTANT_MESSAGE_PREFIX = "Goofy Goober: "
OWNER_USER_ID = 766046835109789716
AI_MODEL = "gemini-flash-lite-latest"
FALLBACK_MODEL = "gemma-4-31b-it"
MAX_CONTEXT_MESSAGES = 8
CHARACTER_LIMIT = 2000
LOG_PROMPTS = True
EMOJIS = {
    ":goob:": "<:goob:1585634547553407069>",
    ":clicked:": "<:clicked:1585634223392301167>",
    ":button:": "<:button:1585634213481292028>",
    ":melon_cursor:": "<:melon_cursor:1585634203205116005>",
    ":dumb_cursor:": "<:dumb_cursor:1585634192220487811>",
    ":cursor:": "<:cursor:1585634171475460136>",
}


def format_emojis(text: str) -> str:
    for name, code in EMOJIS.items():
        text = re.sub(rf"(?<!<a)(?<!<){re.escape(name)}(?!\d+>)", code, text)
    return text


def unformat_emojis(text: str) -> str:
    # Converts Discord emojis like <:name:123456789> or <a:name:123456789> into :name:
    return re.sub(r"<a?:([a-zA-Z0-9_]+):\d+>", r":\1:", text)


try:
    response = requests.get(system_prompt_url)
    if response.status_code == 200:
        system_prompt = response.text
    else:
        print(f"Failed to retrieve file! Status code: {response.status_code}")
except requests.exceptions.RequestException as e:
    print(f"An error occurred trying to get the system prompt: {e}")


async def get_ai_message(formatted_messages: list[ChatCompletionMessageParam]):
    prompt = f"{system_prompt}\nWhen referring to users, use their name without an @ symbol. User messages may be formatted as Username: message. The text before the first colon is the speaker's username and is not part of what they said."

    if remove_original_system_prompt:
        prompt = custom_system_prompt
    elif custom_system_prompt != "":
        prompt += (
            "\n\nIn addition to the system prompt, a custom one was added: "
            + custom_system_prompt
        )

    messages = list(formatted_messages)
    if messages and messages[0]["role"] == "user":
        first_content = messages[0]["content"]
        if isinstance(first_content, str):
            messages[0] = {
                "role": "user",
                "content": f"{prompt}\n\n---\n\n{first_content}",
            }
        elif isinstance(first_content, list):
            messages[0] = {  # type: ignore im genuinely just too lazy for ts
                "role": "user",
                "content": [{"type": "text", "text": prompt}] + first_content,
            }
    else:
        messages.insert(0, {"role": "user", "content": prompt})

    models = [AI_MODEL, FALLBACK_MODEL]

    for model in models:
        options = {}
        if model.startswith("gemma-4"):
            # Turns off thinking!
            options["extra_body"] = {
                "extra_body": {
                    "google": {"thinking_config": {"thinking_level": "minimal"}}
                }
            }

        try:
            completion = await asyncio.wait_for(
                ai_client.with_options(max_retries=0).chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0.6,
                    max_completion_tokens=500,
                    top_p=1,
                    **options,
                ),
                timeout=15,
            )
            if completion.choices:
                text = completion.choices[0].message.content or ""
                # Gemma might put thinking in the reply, so remove it
                # ew open source model
                text = re.sub(
                    r"<thought>.*?(?:</thought>|\Z)", "", text, flags=re.DOTALL
                ).strip()
                if text:
                    return format_emojis(text)
            print(f"{model} returned an empty response", flush=True)
        except Exception as e:
            print(f"{model} failed! {type(e).__name__}: {e}", flush=True)

    return ERROR_MESSAGE


@discord_client.event
async def on_ready():
    await tree.sync()
    print("Bot is logged in and ready!")


@discord_client.event
async def on_message(message: discord.Message):
    if not (
        (discord_client.user in message.mentions or message.guild is None)
        and message.author != discord_client.user
    ):
        return

    async with message.channel.typing():
        messages: list[discord.Message] = []
        messages = [
            m async for m in message.channel.history(limit=MAX_CONTEXT_MESSAGES)
        ]
        messages.reverse()  # Reverse it to make it chronological now

        formatted_messages: list[ChatCompletionMessageParam] = []
        message_ids: list[int] = []

        for m in messages:
            content = m.author.display_name + ": " + unformat_emojis(m.clean_content)
            if m.author == discord_client.user:
                if m.clean_content == ERROR_MESSAGE:
                    continue  # Don't have it knowing it errored!

                message_ids.append(m.id)
                formatted_messages.append(
                    {
                        "role": "assistant",
                        "content": content.removeprefix(
                            ASSISTANT_MESSAGE_PREFIX
                        ),  # Remove so the AI doesn't bug out and go insane
                    }
                )
            else:
                img_data_url = None
                if m.attachments and message.id == m.id:
                    for attachment in m.attachments:
                        if (
                            attachment.content_type
                            and attachment.content_type.startswith("image/")
                        ):
                            raw_bytes = await attachment.read()
                            b64 = base64.b64encode(raw_bytes).decode("utf-8")
                            img_data_url = (
                                f"data:{attachment.content_type};base64,{b64}"
                            )
                            break

                if img_data_url:
                    formatted_messages.append(
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": content},
                                {
                                    "type": "image_url",
                                    "image_url": {"url": img_data_url},
                                },
                            ],
                        }
                    )
                else:
                    formatted_messages.append({"role": "user", "content": content})

        if (
            message.reference
            and message.reference.message_id
            and message.reference.message_id not in message_ids
        ):
            replied_msg = message.reference.resolved
            if not isinstance(replied_msg, discord.Message):  # make sure exists
                try:  # but if not try to fetch it
                    replied_msg = await message.channel.fetch_message(
                        message.reference.message_id
                    )
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    replied_msg = None

            if replied_msg:
                # Check if the replied message was from the bot or a user
                role = (
                    "assistant" if replied_msg.author == discord_client.user else "user"
                )
                replied_content = (
                    replied_msg.author.display_name
                    + ": "
                    + unformat_emojis(replied_msg.clean_content)
                )

                if role == "assistant":
                    replied_content = replied_content.removeprefix(
                        ASSISTANT_MESSAGE_PREFIX
                    )

                    formatted_messages.insert(
                        -1,  # just before current message
                        {
                            "role": "assistant",
                            "content": replied_content,
                        },
                    )
                else:
                    formatted_messages.insert(
                        -1,  # just before current message
                        {
                            "role": "user",
                            "content": replied_content,
                        },
                    )

        message_response = await get_ai_message(formatted_messages)
        await message.reply(message_response[:CHARACTER_LIMIT])


@tree.command(name="ask", description="Ask Goofy Goober a question")
@discord.app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@discord.app_commands.allowed_installs(guilds=True, users=True)
async def ask(interaction: discord.Interaction, question: str):
    await interaction.response.defer()
    question = unformat_emojis(question)

    message_response = await get_ai_message([{"role": "user", "content": question}])
    await interaction.followup.send(
        f"{interaction.user.display_name}: {question}\n{ASSISTANT_MESSAGE_PREFIX}{message_response}"[
            :CHARACTER_LIMIT
        ]
    )


@tree.command(
    name="set_prompt",
    description="YOU DONT GET TO USE ONLY I (and people i allow) DO ASKDLFJALSDKJF",
)
@discord.app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@discord.app_commands.allowed_installs(guilds=True, users=True)
async def set_prompt(interaction: discord.Interaction, prompt: str = ""):
    global custom_system_prompt
    global remove_original_system_prompt

    if (
        interaction.user.id not in admin_user_ids
        and interaction.user.id != OWNER_USER_ID
    ):
        await interaction.response.send_message(
            "nuh uh you no dont use", ephemeral=True
        )
        return

    custom_system_prompt = prompt
    remove_original_system_prompt = True  # Previously as an option but basically always make true because adding doesnt really work

    if LOG_PROMPTS:
        print("Prompt set to '", prompt, "'; set by ", interaction.user.display_name)

    await interaction.response.send_message(
        format_emojis(
            "k set :goob: 🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪"
        ),
        ephemeral=True,
    )


@tree.command(
    name="reset_prompt",
    description="YOU DONT GET TO USE ONLY I (and people i allow) DO ASKDLFJALSDKJF",
)
@discord.app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@discord.app_commands.allowed_installs(guilds=True, users=True)
async def reset_prompt(interaction: discord.Interaction):
    global custom_system_prompt
    global remove_original_system_prompt

    if (
        interaction.user.id not in admin_user_ids
        and interaction.user.id != OWNER_USER_ID
    ):
        await interaction.response.send_message(
            "nuh uh you no dont use", ephemeral=True
        )
        return

    custom_system_prompt = ""
    remove_original_system_prompt = False  # Previously as an option but basically always make true because adding doesnt really work

    if LOG_PROMPTS:
        print("Prompt reset by ", interaction.user.display_name)

    await interaction.response.send_message(
        format_emojis(
            "k reset :goob: 🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪"
        ),
        ephemeral=True,
    )


@tree.command(
    name="bless_user",
    description="YOU NO GET TO USE >:(",
)
@discord.app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@discord.app_commands.allowed_installs(guilds=True, users=True)
async def bless_user(interaction: discord.Interaction, user: discord.User):
    if interaction.user.id != OWNER_USER_ID:
        await interaction.response.send_message(
            "nuh uh you no dont use", ephemeral=True
        )
        return

    admin_user_ids.add(user.id)

    await interaction.response.send_message(
        format_emojis(
            "k blessed :goob: 🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪"
        ),
        ephemeral=True,
    )


@tree.command(
    name="unbless_user",
    description="YOU NO GET TO USE >:(",
)
@discord.app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
@discord.app_commands.allowed_installs(guilds=True, users=True)
async def unbless_user(interaction: discord.Interaction, user: discord.User):
    if interaction.user.id != OWNER_USER_ID:
        await interaction.response.send_message(
            "nuh uh you no dont use", ephemeral=True
        )
        return

    admin_user_ids.discard(user.id)

    await interaction.response.send_message(
        format_emojis(
            "k unblessed :goob: 🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪🫪"
        ),
        ephemeral=True,
    )


discord_client.run(os.environ["DISCORD_BOT_TOKEN"])
