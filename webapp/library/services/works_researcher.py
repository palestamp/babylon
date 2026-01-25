from agents import WebSearchTool, Agent, ModelSettings, TResponseInputItem, Runner, RunConfig, trace
from pydantic import BaseModel

# Tool definitions
web_search_preview = WebSearchTool(
  user_location={
    "type": "approximate",
    "country": None,
    "region": None,
    "city": None,
    "timezone": None
  },
  search_context_size="medium"
)

class BookRefinerySchema(BaseModel):
  works: list[str]


book_refinery = Agent(
  name="Book refinery",
  instructions="""You are a helpful book researcher. You can research and compile a list of chapters or table of contents of specific books.

""",
  model="gpt-5.2-chat-latest",
  tools=[
    web_search_preview
  ],
  output_type=BookRefinerySchema,
  model_settings=ModelSettings(
    store=False
  )
)


class WorkflowInput(BaseModel):
  title: str
  author: str


# Main code entrypoint
def get_book_works(title, author):
  with trace("book_refinery"):
    book_refinery_result_temp = Runner.run_sync(
      book_refinery,
      input=[
        {
          "role": "user",
          "content": [
            {
              "type": "input_text",
              "text": f""" I have a book {title} by {author}.  Please find out a list of stories / chapters in this book and return it to the user.  Only return stories / chapters names."""
            }
          ]
        }
      ],
      run_config=RunConfig(trace_metadata={
        "__trace_source__": "agent-builder",
        "workflow_id": "wf_697650eb15d48190b441be719ec3fb41080d366c8025776e"
      })
    )

    book_refinery_result = {
      "output_text": book_refinery_result_temp.final_output.json(),
      "output_parsed": book_refinery_result_temp.final_output.model_dump()
    }

    return book_refinery_result["output_parsed"].get("works", [])