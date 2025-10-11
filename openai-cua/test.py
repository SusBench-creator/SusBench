from openai import OpenAI
import os
from dotenv import load_dotenv
load_dotenv()

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

response = client.responses.create(
            model="gpt-5-mini",
            input=[
                {"role": "system", "content": "You are a helpful assistant"},
                {"role": "user", "content": f"answer me this question: 1+1? Why?"}
            ],
        )


answer = response.output_text

print(answer)