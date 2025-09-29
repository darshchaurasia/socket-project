.PHONY: zip clean

ZIP=Group133.zip

zip:
	@rm -f $(ZIP)
	@zip -r $(ZIP) . -x "*.pyc" "__pycache__/*" ".venv/*" ".git/*" "*.DS_Store" "dist/*" "build/*"
	@echo "Created $(ZIP)"

clean:
	@rm -f $(ZIP)
