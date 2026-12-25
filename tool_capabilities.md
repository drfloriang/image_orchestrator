The goal of the tool is to sort and homogenize a set of images or fotos from the input folder "images_input" and save the output in another folder "images_output". Those paths later can be customized.

Build a fully local application using a python tech stack, with libraries that allow open-sourcing later.

The tool should read the time stamps and formats of each image, and then rename each image according to its time stamp.
The naming scheme can be customized later, for default use "image_1", "image_2" etc. Take into account the time zones when images where taken for example on vacation in different geographic locations.
The order should correspond to the time stamp in chronological order, so the first images gets "1" etc.

Further, the tool should have an option to homogenize the image format so that all images in the output folder have the same format. The target format should be customizable, be default use jpeg. When the option is checked, all images should be converted in that format. Quality and resolution should be preserved.

The tool should also deduplicate the images, so each image is unique.

Take into account that images might later be added to the folder, and the same feature should work.

A simple UI should have the following: A field to enter the images input path which checks that there are only images in there. If other file formats are in there, this should be told to the user with a warning, and the path should be refused until only image formats are found.
A field to enter the output path. If it doesnt exist yet, it should be created. By default, it creates a copy of the input folder in the same parent directory with the name plus "_sorted".

There should be check boxes for the different additional tasks such as: deduplication, homogenized image format (selectable, by default jpeg).
Finally, there is a big button at the bottom of the page saying "Rearrange images".
We do not need any profile or account management.

The app has to run fully locally on Windows.
Make sure all licenses are opens-ource.
There is an executable that you can double-click to start and execute the program.

Videos: Besides images, the input folder may also contain videos. Only images, only videos or a mix of both are accepted; if anything else is in the folder, an error is shown and the folder is refused.
Images and videos are sorted together by their time stamps into one joint chronological order and share one numbering, for example "image_1.jpg", "image_2.mp4".

A separate check box decides whether all videos are converted to a homogeneous format, by default mp4. H.264 and HEVC videos (most phones) are repackaged as mp4 without quality loss, others are encoded again as H.264 at the same resolution. When the option is unchecked, videos keep their format.
Deduplication also applies to videos with identical content.
